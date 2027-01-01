import re
from typing import NamedTuple

from pd.data.plan import is_outline
from pd.data.records import in_review_rebuild, rebuild_failure, stage_status
from pd.rules import halts
from pd.rules.gate import FAILED, TRIES

KINDS = ("prepare", "brief", "brief-review", "build", "gate", "commit", "review", "fix", "revise", "tests", "curate",
         "finish", "halt", "stage-review", "recover-rebuild", "suite")


class State(NamedTuple):
    """phase: phase.json (brief and record); stages: {stage id: stage file}; last: the previous action's outcome,
    None at the start of a run; settings: build.json, the practice settings and the plan's size; now: the UTC time,
    ISO 8601.

    last is the previous action's args with its kind and stage, updated by what carrying it out found (a halt
    the effects raised goes in as halt: {reason, detail, step?, stage?}); args["run"] carries the run's own
    counts from action to action.
    """
    phase: dict
    stages: dict
    last: dict | None
    settings: dict
    now: str


class Action(NamedTuple):
    """kind is one of KINDS; stage is None for a step of the whole phase."""
    kind: str
    stage: str | None
    args: dict


PASSES = ("conformance", "tests")  # Phase review records still use the conformance key.
TEST_STEPS = ("write", "review", "run")  # the steps of a `tests` action in the order taken
BRIEF_TRIES = 3  # tries of one brief in a run
MAX_REVISIONS = 2  # failure-driven revisions of one stage in a run before the user is asked
SIZE_KINDS = ("limit", "growth", "split", "dense")  # measured kinds the reviser resolves before the ladder does
PRACTICE_CAUSES = ("Causes to check: the brief's line counts leave no room for its goal; the goal needs more "
                   "stages or functions; a contract or helper of the plan forces the code; the code to change is "
                   "outside the stage's files.")
NO_RESULT = "the reviser's report has no result line"
_PRED = re.compile(r"(?:after|parallel with) (\d\d\.\d+)")
_STEP = {**dict.fromkeys(("build", "gate", "commit", "stage-review", "recover-rebuild", "suite"), "build"),
         "brief": "prepare", "brief-review": "prepare",
         **{k: k for k in ("prepare", "tests", "review", "fix", "curate", "finish")}}


def next_action(state: State) -> Action:
    """A halt's args hold its reason, detail, step and next text."""
    last = state.last
    if last and last.get("halt"):
        return _halt_from(last)
    if state.phase["record"].get("built") and all(stage_status(s) == "done" for s in state.stages.values()):
        return Action("finish", None, {"step": "report"})  # finished: report it and write nothing
    if last is None:  # a rerun means the session has handled the halt; resuming reads the records only
        return Action("prepare", None, {"step": "start", "clear_halt": bool(state.phase["record"].get("halt")),
                                        "run": {}})
    action = _AFTER[last["kind"]](state, last, last.get("run", {}))
    failed = action.kind == "revise" or action.args.get("reason") in ("practice-unresolved", "revise-capped")
    if failed and in_review_rebuild(state.phase["record"], action.stage):
        why = action.args.get("listed") or action.args.get("why") or action.args["detail"]
        return Action("recover-rebuild", action.stage, {"why": why, "run": action.args.get("run", {})})
    return action


def call_verdict(exit: int, stalls: int, background: bool, refused: dict | None) -> str:
    """What follows a model call: 'done', 'rerun' (a first stall), 'moved' (a usage refusal) or a halt reason.

    exit is the call's exit, stalls the call's stalls before this one, background whether a background task
    stalled, refused the usage refusal's rate-limit information or None.
    """
    if refused is not None and exit != 0:
        return "moved"
    if exit not in (7, 10):
        return "done"
    # a background task or hung commands would only stall again
    return "stalled" if exit == 10 or background or stalls else "rerun"


def prepared(runs: list[dict]) -> bool:
    # a stalled prepare is not one; older records name it "revise"
    return any(x["stage"] in ("prepare", "revise") and x["exit"] not in (7, 10) for x in runs)


def finding_line(f: dict) -> str:
    return (f"  - {f['level']} {f['kind']} {f['file']}:{f['line']} {f['name']} {f['metric']} "
            f"{f['value']}/{f['limit']}: {f['detail']}")


def practice_line(f: dict) -> str:
    base = re.search(r"\bwas \d+", f["detail"])
    if base:
        return f"{finding_line(f)}; base: {base.group(0)}"
    return finding_line(f) + "; base: " + ("within the limit" if f["edited"] else "new code")


def _halt(reason, detail, step, stage=None):
    return Action("halt", stage, {"reason": reason, "detail": detail, "step": step, "next": halts.NEXT[reason]})


def _halt_from(last):
    h = last["halt"]
    found = _halt(h["reason"], h["detail"], h.get("step", _step_of(last)), h.get("stage", last.get("stage")))
    return found._replace(args={**found.args, "final": True}) if h.get("final") else found


def _step_of(last):
    if last["kind"] == "revise":
        return "build" if last.get("stage") else "prepare"
    if last["kind"] == "finish" and last.get("step") in ("suite", "settle"):
        return "review"
    return _STEP[last["kind"]]


def _after_prepare(state, last, run):
    if last.get("curator"):
        return _after_curate(state, last, run)
    if last["step"] == "start":
        attempted = any(s["record"].get("attempts") for s in state.stages.values())
        fresh = not attempted and not prepared(state.phase["record"].get("runs", []))
        # Only a fresh check validates the models table.
        return _stages(state, run) if attempted else Action("prepare", None, {"step": "check", "fresh": fresh,
                                                                              "run": run})
    if last.get("models_stale"):
        return _halt("models-stale", last["models_stale"], "prepare")
    light = state.settings["size"] == "light"  # its driver-made brief gets no brief review and no prepare reviser
    if last.get("plan_check") and (light or not last["fresh"]):
        return _halt("revise-failed", last["plan_check"], "prepare")
    if last.get("plan_check"):
        return _prepare_revise("none", "plan-check failed", run)
    outline = _first_outline(state)
    if outline:
        return _brief(outline, run, last, {"up": 0}, [])
    if light:
        return _stages(state, run)
    return Action("brief-review", None, {"run": run})


def _after_brief_review(state, last, run):
    found, needed = last["findings"], last["needs_prepare"]
    if found or needed:
        head = f"brief-review: phase {min(state.stages).split('.')[0]}"
        lines = [head, *map(_brief_finding_line, found), *map(_needed_line, needed),
                 *map(_deferred_line, last["deferred"])]
        why = "brief-review findings" if found else "open items of the brief review"
        return _prepare_revise("\n".join(lines), why, run)
    if prepared(state.phase["record"].get("runs", [])):
        return _stages(state, run)
    return _stages(state, run, say="prepare: skipped (nothing unresolved)")


def _brief_finding_line(f):
    text = f"{f['type']} {', '.join(f['stages'])}: {f['evidence']} Recommendation: {f['recommendation']}"
    return _problem_line(text)


def _needed_line(item):
    said = "unanswered" if item["reason"] is None else f"change: {item['reason']}"
    return _problem_line(f"{item['id']} {item['text']}: {said}")


def _deferred_line(item):
    return _problem_line(f"{item['id']} {item['text']}: stays open for the phase review: {item['reason']}")


def _problem_line(text):
    return "  - " + " ".join(text.split())


def _prepare_revise(problem, why, run):
    return Action("revise", None, {"what": "prepare", "problem": problem, "say": f"prepare: {why}", "run": run})


def _first_outline(state):
    return next((sid for sid in build_order(state.stages) if is_outline(state.stages[sid]["brief"])), None)


def _brief(sid, run, last, tried, problems):
    """The brief call for sid; tried holds its ladder step `up` and, for a retry, the `tries` made and the `after`
    folder and `pair` it resumes. fresh and plan_check ride along for the prepare step after, and shown keeps the
    problems this try sees, since its result's problems replace them."""
    return Action("brief", sid, {"tries": 0, **tried, "problems": problems, "shown": problems, "run": run,
                                 "fresh": last["fresh"], "plan_check": last.get("plan_check")})


def _after_brief(state, last, run):
    """A failed try carries at least one problem; the cap counts tries, not up."""
    sid, problems, tries = last["stage"], last.get("problems"), last.get("tries", 0)
    if last.get("questions"):
        return _halt("brief-questions", f"stage {sid}: the brief call asked questions, in questions.json",
                     "prepare", sid)
    if not problems:
        return _after_prepare(state, {**last, "kind": "prepare", "step": "check"}, run)
    if tries + 1 >= BRIEF_TRIES:
        text = "; ".join(f"{p['file'] or p['where']}: {p['msg']}" for p in problems)
        return _halt("brief-failed", f"stage {sid}: the brief failed {BRIEF_TRIES} tries: {text}", "prepare", sid)
    # every try starts from the outline, so a retry sees every earlier try's problems, not only the last one's
    shown = last.get("shown", [])
    resume = {"after": last["folder"], "pair": last["pair"]} if last.get("folder") else {}
    tried = {"up": last["up"], "tries": tries + 1, **resume}
    return _brief(sid, run, last, tried, [*shown, *(p for p in problems if p not in shown)])


def _after_revise(state, last, run):
    sid, word, practice = last.get("stage"), last["word"], last.get("practice")
    step = "build" if sid else "prepare"
    if word is None and practice:
        return _halt("practice-unresolved", f"stage {sid}: the reviser escalated: {last.get('line') or NO_RESULT}\n"
                     f"{last['listed']}", step, sid)
    if word is None:
        return _halt("escalated", last.get("line") or NO_RESULT, step, sid)
    if last.get("plan_check"):
        return _halt("revise-failed", last["plan_check"], step, sid)
    if practice and word == "unchanged":
        return _halt("practice-unresolved", f"stage {sid}: the reviser changed nothing for:\n{last['listed']}", step, sid)
    if sid and word == "revised":
        return _stages(state, _count(run, "practiced" if practice else "revised", sid))
    if sid and last.get("unchanged"):
        return _halt(last["unchanged"], last["why"], step, sid)
    if sid:  # unchanged without a halt goes on
        return _stages(state, run)
    return _after_prepare(state, {"step": "check", "fresh": False}, run)


def _count(run, key, sid):
    counts = run.get(key, {})
    return {**run, key: {**counts, sid: counts.get(sid, 0) + 1}}


def _stages(state, run, **extra):
    order = build_order(state.stages)
    held = next(iter(run.get("saved", {})), None)  # under review: another stage's commit would move HEAD off its save
    sid = held or next((x for x in order if stage_status(state.stages[x]) != "done"), None)
    chosen = _build(state, sid, run) if sid else _tests_then_review(state, run)
    if held and chosen.kind == "halt":
        return Action("stage-review", held, {"op": "restore", "run": run})
    untried = not any(s["record"].get("attempts") for s in state.stages.values())
    if chosen.kind == "build" and state.settings["suite"] and untried and not run.get("suite_started"):
        chosen = Action("suite", None, {"step": "start", "run": {**run, "suite_started": True}})
    return Action(chosen.kind, chosen.stage, {**chosen.args, **extra})


def _tests_then_review(state, run):
    done = state.phase["record"].get("tests", {}).get("done", [])
    # a review after `run` would commit removes and cuts that were never run
    skipped = ("review",) if "run" in done else ()
    step = next((x for x in TEST_STEPS if x not in done and x not in skipped), None)
    if step:
        return Action("tests", None, {"step": step, "run": run})
    return Action("review", None, {"run": run})


def build_order(stages):
    """The stage ids in the order their `order` fields give, ties by stage number; a cycle's stages come last."""
    def pred(sid):
        found = _PRED.match(stages[sid]["brief"]["order"])
        return found.group(1) if found and found.group(1) in stages else None
    order, rest = [], sorted(stages, key=lambda sid: [int(x) for x in sid.split(".")])
    while rest:
        nxt = next((sid for sid in rest if pred(sid) is None or pred(sid) in order), None)
        if nxt is None:
            return order + rest
        order, rest = order + [nxt], [sid for sid in rest if sid != nxt]
    return order


def _uncommitted(stages, sid):
    """The first stage sid builds on or is ordered after that has no commit, or None.

    shortcut: only stages in the state are checked, as it holds one phase's; pass other phases' stages to
    check across phases.
    """
    brief = stages[sid]["brief"]
    order = _PRED.match(brief["order"])
    named = [*([order.group(1)] if order else []), *(x["source"] for x in brief.get("context", {}).get("builds_on", []))]
    return next((d for d in named if d in stages and d != sid and not stages[d]["record"].get("commit")), None)


def _tries(stage):
    """(this revision's attempts, the steps up, its budget stops, the last one's high findings). One step up per TRIES
    failed or rejected attempts, counted over every revision after the last accepted one: a revised brief keeps them."""
    attempts = stage["record"].get("attempts", [])
    tried = [x for x in attempts if x["revision"] == stage["brief"]["revision"]]
    built = max((x["revision"] for x in attempts if x["result"] == "accepted"), default=0)
    up = sum(x["result"] in FAILED for x in attempts if x["revision"] > built) // TRIES
    down = sum(x["result"] == "stopped" for x in tried)
    return tried, up, down, _high(tried[-1]) if tried else []


def _high(attempt):
    return [f for f in attempt.get("measured", []) if f["level"] == "high"]


def _build(state, sid, run):
    stage = state.stages[sid]
    why = None if sid in run.get("saved", {}) else rebuild_failure(state.phase["record"], sid, stage)
    if why == "" or (why is not None and not stage["brief"].get("session_only")):
        return Action("recover-rebuild", sid, {"why": why, "run": run})
    dep = _uncommitted(state.stages, sid)
    if dep:
        return _halt("dependency", f"stage {sid} builds on {dep}, which is not committed", "build", sid)
    if stage["brief"].get("session_only"):
        return _halt("session-only", f"stage {sid} is built in the session", "build", sid)
    tried, up, down, high = _tries(stage)
    if down and any(x["result"] in FAILED for x in tried):
        return _failed(sid, run, "revise-capped", "its builds both failed and reached their budget", high)
    if _practice_now(stage["brief"], tried, high):
        return _failed(sid, run, None, "measured", high)
    return Action("build", sid, {"fix": bool(stage["record"].get("commit")), "up": up, "down": down,
                                 "shelve": not run.get("restarted"), "run": run})


def _practice_now(brief, tried, high):
    """Whether the reviser takes the stage before the rest of its ladder: a second failure on a size kind, a
    boundary finding (another module's private name: a gap in the plan's contracts, which a stronger model cannot
    close), or an orphan defined outside the stage's files."""
    sized = sum(any(f["kind"] in SIZE_KINDS for f in _high(x)) for x in tried)
    paths = {f["path"] for f in brief["files"]}
    return sized >= 2 or any(f["kind"] == "boundary" or (f["kind"] == "orphan" and f["file"] not in paths)
                             for f in high)


def _failed(sid, run, unchanged, why, high):
    """A stage that cannot be built on its revision: revise the phase for it on a clean tree. An unchanged answer
    halts with the reason unchanged, or with None goes on down the ladder; high findings take the practice route."""
    if sid in run.get("saved", {}):
        return Action("stage-review", sid, {"op": "restore", "run": run})
    if high:
        practiced = run.get("practiced", {}).get(sid, 0)
        listed = "\n".join(map(practice_line, high))
        if practiced >= MAX_REVISIONS:
            return _halt("practice-unresolved", f"stage {sid} was revised {practiced} times for its findings:\n{listed}",
                         "build", sid)
        return Action("revise", sid, {"what": "revise", "practice": True, "premium": practiced == 1, "listed": listed,
                                      "problem": f"practice: stage {sid}\n{listed}\n{PRACTICE_CAUSES}", "clean": True,
                                      "say": f"stage {sid}: revising for its measured findings", "run": run})
    times = run.get("revised", {}).get(sid, 0)
    if times >= MAX_REVISIONS:
        return _halt("revise-capped", f"stage {sid} was revised {times} times for failures in this run; then: {why}",
                     "build", sid)
    return Action("revise", sid, {"what": "revise", "problem": f"stage {sid}: {why}", "unchanged": unchanged,
                                  "why": why, "clean": True, "say": f"stage {sid}: revising: {why}", "run": run})


def _after_build(state, last, run):
    sid = last["stage"]
    if last.get("tried_out"):  # can-try refused the routed pair: the ladder is used up
        tried, _, _, high = _tries(state.stages[sid])
        why = f"every model pair of its ladder was tried; the last attempt: {tried[-1]['why'] if tried else ''}"
        return _failed(sid, run, "revise-capped", why, high)
    return Action("gate", sid, {"op": "record", "fix": last["fix"], "down": last["down"], "call": last["call"],
                                "run": run})


def _after_gate(state, last, run):
    sid, call = last["stage"], last.get("call", {})
    if last["op"] == "reject":  # the reject's run holds the try's patch, so the retry after then names it
        return _with_run(last["then"], run) if last["then"] else _stages(state, run)
    if last["code"] == 4:
        return _halt("build-error", call.get("stderr", ""), "build", sid)
    accepted = last["code"] == 0
    stopped = stop_why(call.get("report") or {})
    if stopped or (accepted and call.get("edited")):
        why = stopped or "edited the plan"
        if stopped and call.get("folder"):  # the report's reason says why; report.md the rest
            why += f" (the builder's report: `{call['folder']}/report.md`)"
        then = _failed(sid, run, "builder-stopped", why, _high(last["attempt"])) if stopped else None
        return Action("gate", sid, {"op": "reject", "why": why, "then": then, "run": run}) if accepted else then
    if accepted:
        return _accepted(state, sid, run)
    if last["code"] == 6:  # an earlier stage broke a check: the reviser reopens it, sparing this stage's ladder
        return _failed(sid, run, "revise-capped", state.stages[sid]["record"]["attempts"][-1]["why"], [])
    if last["code"] == 3 and not last["down"]:  # the revision's first budget stop: the reviser may split the stage
        return _failed(sid, run, None, "its build reached its budget", [])
    return _tried_again(state, run, last["attempt"])


def _accepted(state, sid, run):
    """A light plan's accepted stage gets no stage review."""
    if state.settings["size"] == "light":
        return _after_stage_review(state, {"stage": sid, "verdict": "commit"}, run)
    return Action("stage-review", sid, {"op": "review", "run": run})


def _tried_again(state, run, attempt):
    """The step after a failed or budget-stopped attempt, on a clean tree when it has no check or finding to repair: a
    refused edit left in the tree would count as there before the next try."""
    unchecked = not attempt["checks"] and not attempt["measured"]
    return _stages(state, run, **({"clean": True} if unchecked else {}))


def stop_why(report: dict) -> str | None:
    if report.get("result") != "stopped":
        return None
    return (report["reason"] or {}).get("why") or "the builder stopped"


def _with_run(action, run):
    return Action(action.kind, action.stage, {**action.args, "run": run}) if "run" in action.args else action


def _after_stage_review(state, last, run):
    if last["verdict"] != "commit":
        return _stages(state, run)
    if state.settings["suite"] and state.phase["record"].get("review_restarts"):
        return Action("suite", last["stage"], {"step": "rebuild", "run": run})
    return Action("commit", last["stage"], {"run": run})


def _after_suite(state, last, run):
    if last["step"] == "start":  # A failing start run does not block the first build.
        return _stages(state, run, clean=True)
    if not last["failed"]:
        return Action("commit", last["stage"], {"run": run})
    return Action("gate", last["stage"], {"op": "reject", "why": last["failed"], "then": None, "run": run})


def _after_commit(state, last, run):
    if not last.get("refused"):
        return _stages(state, run)
    # rejected first, so a rerun builds the stage again
    why = f"commit: {last['refused']}"
    return Action("gate", last["stage"], {"op": "reject", "why": why, "then": _halt("build-error", why, "build",
                                                                                   last["stage"]), "run": run})


def _after_tests(state, _last, run):
    return _stages(state, run)


def _after_curate(state, _last, run):
    if "curator" in state.phase["record"]:  # only a finished step is recorded
        return Action("finish", None, {"step": "finish", "run": run})
    return Action("curate", None, {"run": run})


def _after_review(_state, last, run):
    return Action("fix", None, {"found": last["found"], "run": run})


def _after_fix(state, last, run):
    if last.get("restart"):  # a finding's revision reopened the stage: rebuild it, then review again
        return _stages(state, {"restarted": last["restart"], "practiced": {last["restart"]: 1}})
    return Action("finish", None, {"step": "suite" if state.settings["suite"] else "settle", "run": run})


def _after_finish(_state, last, run):
    if last["step"] == "suite" and last.get("failed"):  # a failing suite no fix repaired must not let the phase finish
        return _halt("suite-failed", last["failed"], "review")
    if last["step"] == "suite":
        return Action("finish", None, {"step": "settle", "run": run})
    if last["step"] == "settle" and last.get("asked"):
        return _halt("plan-gap" if last.get("gap") else "question", "\n".join(last["asked"]), "review")
    return Action("finish", None, {"step": "finish" if last["step"] == "settle" else "report", "run": run})


_AFTER = {"prepare": _after_prepare, "brief": _after_brief, "brief-review": _after_brief_review,
          "revise": _after_revise, "build": _after_build,
          "gate": _after_gate, "commit": _after_commit, "review": _after_review, "fix": _after_fix,
          "tests": _after_tests, "curate": _after_curate, "finish": _after_finish,
          "stage-review": _after_stage_review, "recover-rebuild": _after_commit, "suite": _after_suite}
