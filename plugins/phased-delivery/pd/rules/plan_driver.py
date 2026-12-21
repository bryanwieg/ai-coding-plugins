"""The plan driver's decisions: the next planning step from the plan folder's state.

Pure: no file, process or clock access; the loop in pd.services.run_plan reads the state and carries out each
action.
"""
from itertools import chain
from typing import NamedTuple

from pd.rules.driver import NEXT, Action
from pd.rules.plan import brief_items
from pd.rules.plan_entries import is_check, last_run, layer_session, review_layer, stale_keys
from pd.rules.revise_gate import FITS, first_verdicts

# The steps an action names, in the order a plan takes them.
KINDS = ("plan", "architecture", "revise", "check", "outline", "outline-review", "finish", "halt")
REVIEW_KINDS = ("architecture", "outline-review")
TRIES = 3  # D6: a layer's tries on its pick under one key; the third failure is followed by one step-up try
FAILED = {"plan": "plan-failed", "architecture": "plan-failed", "outline": "outline-failed",
          "outline-review": "outline-failed"}

# What the session does about each plan halt before rerunning the driver.
PLAN_NEXT = {
    **NEXT,
    "questions": "A planning call asked the questions in questions.json: answer them with the user, put the answers "
                 "in the spec or the design, then rerun; the layer that asked is called again.",
    "plan-failed": "plan.json, or its revise after the architecture review, did not pass its gate in three tries "
                   "and one step-up try, or the reviewer's check of the fresh revise still held a verdict `not "
                   "resolved` or `upheld` or a new finding: read the problems, or the findings with the reviewer's "
                   "verdicts, in the detail, settle their cause with the user in the spec or the design, then rerun.",
    "outline-failed": "A phase's outline, or its revise after the outline review, did not pass its gate in three "
                      "tries and one step-up try, or the reviewer's check of the fresh revise still held a verdict "
                      "`not resolved` or `upheld` or a new finding: read the problems, or the findings with the "
                      "reviewer's verdicts, in the detail, settle their cause with the user in the spec, the design "
                      "or plan.json, then rerun.",
}


class PlanState(NamedTuple):
    """What the next planning step is decided from.

    plan: plan.json, None before level 1 wrote it; phases: {phase number: {stage id: stage file}} of each phase
    folder holding a phase.json; planning: planning.json, its runs' gate the gate's errors and findings the
    review's; last: the previous action's outcome, None at the start of a run; size: full or quick; settings:
    build.json's keys; now: the driver clock's epoch seconds.

    last is the previous action's args with its kind, updated by what carrying it out found: result (planner_call's,
    failed when the gate failed), problems (the gate's or the last full check's errors), findings (a review's),
    questions, outside; a halt the effects raised goes in as halt: {reason, detail}. args["run"] carries the run's
    tries: {layer key: failed tries}; a layer key is `<layer>[ NN] draft|files|revise|fresh`.

    A call's args may also hold resume {after: the layer session run's call folder, pick: its `model effort`} for a
    re-entry or retry on that session, or step_up {from: the session's pick, failed: the problem lists of the 3 failed
    tries} for the one try after them, which holds no resume.

    A revise's args also hold review (true on every revise after a review), findings (all it addresses), now (the
    review's now findings it must answer, absent on a plan-findings revise), fresh (true for the fresh revise) and
    verdicts (the check's, given to a fresh revise); its outcome adds answers (its finding_answers). A check's args
    are layer (the review's), phase, step `check`, up, run, answered (the now findings the revise answered), answers
    and, to resume the review's session, after and pair; its outcome adds verdicts and findings (the new ones).
    """
    plan: dict | None
    phases: dict
    planning: dict
    last: dict | None
    size: str
    settings: dict
    now: float
    hashes: dict | None = None  # the plan folder's entry hashes now, as a run's `seen` stamp holds them; None: unknown


def next_plan_action(state: PlanState) -> Action:
    """The next planning step for state; a call's args hold its layer, phase and up, a halt's its reason, detail,
    step and next text."""
    last = state.last
    if last and last.get("halt"):
        return _halt(last["halt"]["reason"], last["halt"]["detail"], last.get("layer"), last.get("phase"))
    if last is None:  # a rerun means the session has handled the halt: the tries start again
        return _forward(state, {"tries": {}}, {})
    run = last["run"]
    if last["kind"] == "finish":
        return _after_check(state, last, run)
    if last["result"] == "questions":
        return _halt("questions", f"the {last['layer']} call asked {len(last['questions'])} questions",
                     last["layer"], last["phase"], questions=last["questions"])
    if last["kind"] in REVIEW_KINDS:
        return _after_review(state, last, run)
    return _after_call(state, last, run)


def _halt(reason, detail, layer, phase, **extra):
    return Action("halt", None, {"reason": reason, "detail": detail, "step": layer, "layer": layer, "phase": phase,
                                 "stage": None, "next": PLAN_NEXT[reason], **extra})


def _key(layer, phase):
    return layer if phase is None else f"{layer} {phase}"


def _tries_key(layer, phase, kind):
    """The run["tries"] key of a layer's draft, files, revise or fresh tries."""
    return f"{_key(layer, phase)} {kind}"


def _layer_of(kind, phase):
    if kind != "revise":
        return kind
    return "plan" if phase is None else "outline"


def _call(state, kind, phase, run, extra):
    args = {"layer": _layer_of(kind, phase), "phase": phase, "up": 0, "run": run, **extra}
    return Action(kind, None, {**args, **_resume(state, args)})


def _resume(state, a):
    """resume {after, pick} for a plan or outline call that continues its layer's session within the hour, whatever
    the tries hold. A review layer, a step-up try, a fresh revise's first try and the first revise of now findings
    stored without ids start a new session."""
    if a["layer"] in REVIEW_KINDS or "step_up" in a or (a.get("fresh") and not a.get("retry")) or _unanswered(a):
        return {}
    session = layer_session(state.planning, a["layer"], a["phase"], state.now)
    if session and a.get("fresh") and not _after_checks(state.planning["runs"], session, a["phase"]):
        return {}  # the failed fresh try left no session: the layer's last one is the author's, not to be called again
    return {"resume": {"after": session["folder"], "pick": session["pick"]}} if session else {}


def _unanswered(a):
    """Whether a is the first try of a revise of now findings that takes no answers: their review was stored without
    ids, and it runs as it did before ids."""
    stepped = _tries_key(a["layer"], a["phase"], "revise") in a["run"].get("stepped", {})
    return bool(a.get("review") and "now" not in a and not a.get("retry") and not stepped
                and any(f["when"] == "now" for f in a["findings"]))


def _answerable(now):
    """The `now` arg of a revise of the now findings: left out when one holds no id, as in a review stored before ids."""
    return {"now": now} if all("id" in f for f in now) else {}


def _after_checks(runs, session, phase):
    """Whether the run session is comes after the review layer's last accepted check run of phase."""
    checks = [i for i, r in enumerate(runs) if is_check(r, review_layer(phase), phase)]
    return not checks or runs.index(session) > checks[-1]


def _done(planning, layer, phase):
    """The last accepted run of layer for phase in planning.json, None when there is none."""
    at = last_run(planning.get("runs", []), layer, phase, True)
    return planning["runs"][at] if at >= 0 else None


def _result(planning, layer, phase):
    """The result of the last run of layer for phase in planning.json, None when there is none."""
    runs = planning.get("runs", [])
    at = last_run(runs, layer, phase, False)
    return runs[at]["result"] if at >= 0 else None


def _unrevised(planning, review, layer, phase):
    """The now findings of the last accepted review run of phase when no accepted run of layer followed it: its
    revise has not passed yet, as after a halt."""
    runs = planning.get("runs", [])
    at = last_run(runs, review, phase, True)
    if at < 0 or last_run(runs, layer, phase, True) > at:
        return []
    return [f for f in runs[at].get("findings") or [] if f["when"] == "now"]


def mark_unlisted(plan: dict, findings: list[dict], plan_folder: str) -> list[dict]:
    """findings with each one whose files name a path no phase of plan lists marked when plan: its fix needs a plan
    revise first, never a phase's notes."""
    return [{**f, "when": "plan"} if _unlisted(plan, f, plan_folder) else f for f in findings]


def unlisted_problems(plan: dict, findings: list[dict], plan_folder: str) -> list[dict]:
    """The gate problems of a plan revise after the plan findings: each path of theirs plan's phases still lack."""
    paths = sorted(set().union(*(_unlisted(plan, f, plan_folder) for f in findings if f["when"] == "plan")))
    return [{"file": "plan.json", "where": p, "kind": "files", "level": "error",
             "msg": f"{p}: a review finding needs it, but no phase's files list it; add it to the phase that edits it"}
            for p in paths]


def _unlisted(plan, f, plan_folder):
    paths = {p for p in f.get("files", []) if not (p + "/").startswith(plan_folder + "/")}
    return paths - set().union(*map(_files, plan["phases"]))


def _files(ph):
    return {x["path"] for x in ph.get("files", [])}


def _plan_findings(r):
    """The findings an accepted outline review run r marked plan, or an outline run r's files request."""
    if (r["layer"], r["result"]) not in (("outline-review", "accepted"), ("outline", "files")) or r.get("listed"):
        return []  # a files request the driver listed itself needs no plan revise
    if r.get("step") == "check":
        return []  # a check's new findings go to its fresh revise
    return [f for f in r.get("findings") or [] if f["when"] == "plan"]


def _unreplanned(planning):
    """The plan findings of each accepted outline review or outline files request with no accepted plan revise after
    it."""
    runs = planning.get("runs", [])
    return list(chain.from_iterable(map(_plan_findings, runs[last_run(runs, "plan", None, True) + 1:])))


def _moved(state, phase):
    """The plan findings the last plan revise moved into phase's files after phase was outlined: its outline takes
    them again."""
    runs = state.planning.get("runs", [])
    outlined, revised = last_run(runs, "outline", phase, True), last_run(runs, "plan", None, True)
    files = set().union(*(_files(ph) for ph in state.plan["phases"] if ph["phase"] == phase))
    between = chain.from_iterable(map(_plan_findings, runs[outlined + 1:max(revised, outlined + 1)]))
    return [f for f in between if files & set(f.get("files", []))]


def _kept(planning, phase):
    """D6: the architecture review's build findings for phase, which go to its outline."""
    review = _done(planning, "architecture", None) or {}
    return [f for f in review.get("findings") or [] if f["when"] == "build" and f["phase"] == phase]


def _revise(state, phase, now, run, extra):
    return _call(state, "revise", phase, run, {**extra, "review": True, "findings": now})


def _check(state, review, phase, run, extra):
    """The reviewer check of a revise's answers, in the review's session when it left one within the hour."""
    held = layer_session(state.planning, review, phase, state.now)
    session = {"after": held["folder"], "pair": held["pick"]} if held and "step_up" not in extra else {}
    return _call(state, "check", phase, run, {"layer": review, "step": "check", **session, **extra})


def _unmet(answers, verdicts):
    """The verdicts that leave an answer unsettled: the first one of its id when it is not the one its kind of answer
    passes with, and a made-up one for an answer the check gave none."""
    given = first_verdicts(verdicts)
    none = {"verdict": "missing", "reason": "the check gave no verdict"}
    gave = [given.get(a["id"], {"id": a["id"], **none}) for a in answers]
    return [v for v, a in zip(gave, answers) if v["verdict"] != FITS[a["answer"]][0]]


def _answered_by(planning, phase):
    """(the revise run, the accepted check run after it or None) when an accepted run of phase's revising layer that
    holds `revise` followed the review's last accepted run; None else."""
    runs, review = planning.get("runs", []), review_layer(phase)
    at, revised = last_run(runs, review, phase, True), last_run(runs, _layer_of("revise", phase), phase, True)
    if at < 0 or revised < at or not runs[revised].get("revise"):
        return None
    after = [r for r in runs[revised + 1:] if is_check(r, review, phase)]
    return runs[revised], (after[-1] if after else None)


def _asked(planning, phase):
    """The now findings the review's revise answers: the review's last accepted run's and those its accepted checks
    added."""
    runs, review = planning.get("runs", []), review_layer(phase)
    at = last_run(runs, review, phase, True)
    new = chain.from_iterable(r.get("findings") or [] for r in runs[at + 1:] if is_check(r, review, phase))
    return [f for f in runs[at].get("findings") or [] if f["when"] == "now"] + list(new)


def _pending(state, phase, run, extra):
    """The step the last accepted review of phase still needs, None when none: the revise of its now findings (an
    outline's with the plan findings moved into it), the reviewer check of a revise that answered them, or the fresh
    revise after a check that left a verdict or a finding."""
    review = review_layer(phase)
    if now := _unrevised(state.planning, review, _layer_of("revise", phase), phase):
        moved = _moved(state, phase) if phase else []
        return _revise(state, phase, now + moved, run, {**extra, **_answerable(now)})
    if (held := _answered_by(state.planning, phase)) is None:
        return None
    (revise, check), now = held, _asked(state.planning, phase)
    if check is None:
        ids = {a["id"] for a in revise["answers"]}
        answered = [f for f in now if f.get("id") in ids]
        return _check(state, review, phase, run, {"answered": answered, "answers": revise["answers"]})
    verdicts = check.get("verdicts") or []
    if not (_unmet(revise["answers"], verdicts) or check.get("findings")):
        return None
    return _revise(state, phase, now, run, {"verdicts": verdicts, **extra, "now": now, "fresh": True})


def _stale(state, phase):
    """Whether phase's own plan.json entries changed after its outline was accepted: they differ from what its last
    accepted outline run saw. Never with the hashes unknown or for a run stamped with none, as one planned before
    0.63.0."""
    seen = (_done(state.planning, "outline", phase) or {}).get("seen")
    return bool(state.hashes and seen and stale_keys(state.plan, phase, seen, state.hashes))


def _needs_review(planning, phase):
    runs = [r for r in planning.get("runs", []) if not r.get("revise")]
    return last_run(runs, "outline", phase, True) > last_run(runs, "outline-review", phase, True)


def _forward(state, run, extra):
    """The first step not taken yet: level 1, its review and revise, then each phase's outline, its review and
    revise, then the check. A phase whose plan entries changed after its outline was accepted is outlined again
    first, so neither its review nor the check reads an outline older than the plan."""
    full, planning = state.size == "full", state.planning
    if state.plan is None:
        return _call(state, "plan", None, run, extra)
    if step := _pending(state, None, run, extra):
        return step
    if replan := _unreplanned(planning):  # before the plain plan call: a revise that halted keeps its findings
        return _revise(state, None, replan, run, extra)
    if _result(planning, "plan", None) not in (None, "accepted"):  # a plan.json that failed its gate, as after a halt
        return _call(state, "plan", None, run, extra)
    if full and _done(planning, "architecture", None) is None:
        return _call(state, "architecture", None, run, extra)
    for n in [ph["phase"] for ph in state.plan["phases"]]:
        moved = _moved(state, n)
        if step := _pending(state, n, run, extra):
            return step
        if n not in state.phases or _result(planning, "outline", n) != "accepted" or moved or _stale(state, n):
            return _call(state, "outline", n, run, {**extra, "findings": _kept(planning, n) + moved})
        if full and (_done(planning, "outline-review", n) is None or _needs_review(planning, n)):
            return _call(state, "outline-review", n, run, extra)
    return Action("finish", None, {"step": "check", "run": run, **extra})


def _after_call(state, last, run):
    if last["result"] == "accepted":
        return _after_verdicts(state, last, run) if last["kind"] == "check" else _forward(state, run, {})
    if last["result"] == "files":
        return _after_files(state, last, run)
    layer, phase, gated = last["layer"], last["phase"], last.get("problems")
    problems = gated or [_try_problem(last)]
    if layer == "outline" and gated and not last.get("review"):
        # a depends problem is fixed in plan.json, which the outline call cannot edit
        return _retry(state, run, _first_home(state, problems), last)
    return _retry(state, run, (layer, phase, problems), last)


def _after_files(state, last, run):
    """An outline's files request, counted under the outline's files key: the phase's outline again with the requests
    when the driver listed their paths, else a plan revise gated on listing them, which the outline follows. The
    call that follows a listed request is the one that asked: the revise after the review when its findings are
    not revised yet, and it keeps the plan findings moved into the phase."""
    phase = last["phase"]
    key = _tries_key("outline", phase, "files")
    tries = run["tries"].get(key, 0) + 1
    paths = ", ".join(sorted(set(chain.from_iterable(f["files"] for f in last["findings"]))))
    if tries >= TRIES:
        detail = f"{_key('outline', phase)} asked for unlisted files {tries} times: {paths}"
        return _halt(FAILED["outline"], detail, "outline", phase)
    run = {**run, "tries": {**run["tries"], key: tries}}
    if not last.get("listed"):
        return _revise(state, None, last["findings"], run, {})
    asked = _moved(state, phase) + last["findings"]
    keep = {"up": last.get("up", 0)}  # a request is no failed try: the call keeps the step and, after a step-up try, its session
    carried = {k: last[k] for k in ("fresh", "verdicts") if k in last}  # the revise that asked is called again
    if now := last.get("now") or _unrevised(state.planning, "outline-review", "outline", phase):
        return _revise(state, phase, now + asked, run, {**keep, **carried, **_answerable(now)})
    return _call(state, "outline", phase, run, {"findings": _kept(state.planning, phase) + asked, **keep})


def _after_review(state, last, run):
    if last["result"] != "accepted":
        return _retry(state, run, (last["layer"], last["phase"], [_try_problem(last)]), last)
    findings = last.get("findings") or []
    now = [f for f in findings if f["when"] == "now"]
    build = [f for f in findings if f["when"] == "build"]
    # D6: an outline review's build findings go into its phase's notes; the architecture review's to the outlines
    extra = {"notes": build} if build and last["kind"] == "outline-review" else {}
    if replan := [f for f in findings if f["when"] == "plan"]:  # a file no phase lists: plan.json first
        return _revise(state, None, replan, run, extra)
    if now:
        return _revise(state, last["phase"], now, run, {**extra, **_answerable(now)})
    return _forward(state, run, extra)


def _after_verdicts(state, last, run):
    """An accepted check: planning goes on when every verdict is resolved or withdrawn and it found nothing new, else
    the fresh revise follows, and after a fresh revise's check the halt."""
    phase = last["phase"]
    layer, unmet = _layer_of("revise", phase), _unmet(last["answers"], last["verdicts"])
    if not (unmet or last["findings"]):
        return _forward(state, run, {})
    if ((_done(state.planning, layer, phase) or {}).get("revise") or {}).get("session") != "fresh":
        return _forward(state, run, {"verdicts": last["verdicts"]})
    held = [f"{v['id']} {v['verdict']}: {v['reason']}" for v in unmet]
    held += [f"{f['id']} new finding: {f['evidence']}" for f in last["findings"]]
    detail = f"the reviewer's check of the fresh revise of {_key(layer, phase)} found: {'; '.join(held)}"
    return _halt(FAILED[layer], detail, layer, phase)


def _after_check(state, last, run):
    problems = last.get("problems") or []
    if last["step"] == "report" or not problems:
        return Action("finish", None, {"step": "report", "run": run})
    return _retry(state, run, _first_home(state, problems), last)


def _retry(state, run, target, last):
    """The target layer again with its problems, an outline with its kept build findings too, the revise after a
    review again with its findings, or a reviewer check again with its answers. Each failure is counted under the
    target's draft key, or its revise key for a revise after a review, its fresh key for a fresh revise; the third is
    followed by one step-up try, and a failed step-up try halts. last is the failed step's outcome."""
    layer, phase, problems = target
    kind = last["kind"]
    key = _tries_key(layer, phase, _tries_kind(last))
    stepped = {**run.get("stepped", {}), **({key: last["step_up"]["from"]} if last.get("step_up") else {})}
    if key in stepped:  # the step-up try, or a try after its files request, failed
        # an outline gate's depends problem retries plan.json, but the outline is what failed: its halt allows the
        # plan.json change
        ran = _pick_of(state, last, layer, phase)
        detail = f"{key} failed at its step-up, from {stepped[key]} to {ran}: {_text(problems)}"
        return _halt(FAILED["outline" if kind == "outline" else layer], detail, layer, phase)
    run = _counted(run, key, problems)
    carry = _again(last, (layer, phase))
    if run["tries"][key] >= TRIES:  # the third failure: one step up from the failed try's pick, a new session
        step = {"from": _pick_of(state, last, layer, phase), "failed": run["failed"][key][-TRIES:]}
        carry = {"up": 1, "step_up": step}
        run = {**run, "stepped": {**run.get("stepped", {}), key: step["from"]}}
    again = {"problems": problems, **carry}
    if kind == "check":
        return _check(state, layer, phase, run, {"answered": last["answered"], "answers": last["answers"], **again})
    if last.get("review"):
        given = {k: last[k] for k in ("now", "fresh", "verdicts") if k in last}
        return _call(state, "revise", phase, run, {"review": True, "findings": last["findings"], **given, **again})
    name = "revise" if layer == "plan" and kind != "plan" else layer
    kept = {"findings": _kept(state.planning, phase)} if layer == "outline" else {}
    return _call(state, name, phase, run, {**kept, **again})


def _tries_kind(last):
    """The tries key of a failed step: a fresh revise's, a revise after a review's, else its layer's draft."""
    if last.get("fresh"):
        return "fresh"
    return "revise" if last.get("review") else "draft"


def _counted(run, key, problems):
    """run with one more failed try under key, its problems kept in run["failed"]."""
    failed = run.get("failed", {})
    return {**run, "tries": {**run["tries"], key: run["tries"].get(key, 0) + 1},
            "failed": {**failed, key: [*failed.get(key, []), problems]}}


def _again(last, target):
    """A retry keeps the failed step's up when it is of the same layer and phase, else starts at 0."""
    same = last["kind"] != "finish" and (last["layer"], last["phase"]) == target
    return {"retry": True, "up": last.get("up", 0) if same else 0}


def _pick_of(state, last, layer, phase):
    """The `model effort` the last try of layer for phase ran on: last's pair when last is that layer's, else the
    layer's last run in planning.json."""
    pair = last.get("pair") if (last.get("layer"), last.get("phase")) == (layer, phase) else None
    if pair:
        return pair["name"]
    picks = [r["pick"] for r in state.planning.get("runs", []) if (r["layer"], r.get("phase")) == (layer, phase)
             and r.get("pick")]
    return picks[-1] if picks else None


def _try_problem(last):
    """A failed try with no gate problems as one: rejected for its changes, or a call that gave no usable output."""
    outside = last.get("outside") or []
    changed = f": it changed {', '.join(outside)}, and planning calls change nothing" if outside else ""
    return {"file": "", "where": _key(last["layer"], last["phase"]), "kind": last["result"],
            "msg": f"the last try was {last['result']}{changed}"}


def _text(problems):
    return "; ".join(f"{p['file'] or p['where']}: {p['msg']}" for p in problems)


def _first_home(state, problems):
    """(layer, phase, its problems) of the first layer, plan before each phase in order, where a problem's fix
    lives."""
    homes = [_home(state, p) for p in problems]
    order = [("plan", None), *(("outline", ph["phase"]) for ph in state.plan["phases"])]
    layer, phase = next(h for h in order if h in homes)
    return layer, phase, [p for p, h in zip(problems, homes) if h == (layer, phase)]


def _home(state, p):
    """(layer, phase) where p's fix lives, not the file p names."""
    plan = state.plan
    if p["kind"] == "registry":  # the later stage provider; an existing entry has no outline to fix
        providers = sorted(n for n, stages in state.phases.items() if p["where"] in _provided(stages))
        return _outline_of(plan, providers[-1] if providers else None)
    if p["kind"] == "depends":
        return "plan", None
    return _outline_of(plan, next((ph["phase"] for ph in plan["phases"] if p["file"].startswith(ph["dir"] + "/")),
                                  None))


def _provided(stages):
    return {c["name"] for _, c in brief_items(stages, "provides")}


def _outline_of(plan, phase):
    if phase in [ph["phase"] for ph in plan["phases"]]:
        return "outline", phase
    return "plan", None
