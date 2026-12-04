"""The driver's loop: reads a phase's state, asks pd.rules.driver for the next action and carries it out, as
run-phase.py's run did: prepare, revise, build, gate and commit here, review, fix and finish in review_fix."""

import os
import re
import time

from pd.data.files import load_json, save_json
from pd.data.records import set_halt
from pd.render.inputs import failed_patch_line
from pd.render.report import halted_line, report
from pd.rules.driver import State, next_action
from pd.rules.review import entry_key
from pd.rules.routing import request
from pd.services.calls import call, keep_handoff, keep_patch, premium_pair, record_charged, stage_pair
from pd.services.gate import STAGE_FILE, Refused
from pd.services.inputs import PLUGIN, call_inputs
from pd.services.review_fix import NAMES, carry
from pd.services.run_context import Halt, gated, last_line, phase_record, restore, say

STATS = os.path.join(PLUGIN, "scripts", "stage-stats.sh")
CODES = {"accepted": 0, "failed": 1, "stopped": 3, "error": 4}  # build-check.py record's exit for its result
REVIEW_FILE = re.compile(r"review(?:-[a-z0-9]+)*-(\d+)\.json")


def run(ctx) -> int:
    """Builds ctx's phase (run_context.context's); 0 built, 10 halted. The report goes to stdout."""
    last = None
    while True:
        phase = load_json(os.path.join(ctx.pdir, "phase.json"))
        action = next_action(State(phase, _stages(ctx), last, ctx.settings, _utc(ctx.clock.now())))
        if action.kind == "halt" or action.args.get("step") == "report":
            return _end(ctx, action)
        last = {"kind": action.kind, "stage": action.stage, **action.args, **_carry(ctx, action)}


def _carry(ctx, action):
    """What carrying out action found, a Halt raised in it as {halt}."""
    args = action.args
    if args.get("say"):
        say(args["say"])
    if args.get("clean"):
        restore(ctx)
    if args.get("restore"):
        restore(ctx, args["restore"])
    try:
        found = STEPS.get(action.kind, carry)(ctx, action)
    except Halt as h:
        where = {k: v for k, v in (("step", h.step), ("stage", h.stage)) if v}  # else the rules name them
        return {"halt": {"reason": h.reason, "detail": h.detail, **where}}
    if action.kind == "finish" and args["step"] == "finish":
        say("finish: built")
    return found


def _end(ctx, action):
    """Write the halt action's halt, or none for a report, then print the report: the run's exit."""
    a = action.args
    halt = {"step": a["step"], "stage": action.stage, "reason": a["reason"], "detail": a["detail"],
            "next": a["next"]} if action.kind == "halt" else None
    if halt and halt["step"] in ("build", "fix"):
        restore(ctx)  # a rerun starts from a clean tree
    if halt:
        _save_halt(ctx, halt)
        say(halted_line(halt))
    print("\n".join(_report(ctx, halt)))
    return 10 if halt else 0


def _report(ctx, halt):
    rec = phase_record(ctx)
    # the record has findings only for review files that passed their checks; each entry is read from its own
    found = [load_json(os.path.join(ctx.pdir, NAMES[entry_key(x)[:2]]))["findings"][x["index"]]
             for x in rec.get("findings", [])]
    stats = None if halt else ctx.runner.run(["sh", STATS, f"{rec['start_commit']}..HEAD"], ctx.top).out
    return report(os.path.basename(ctx.pdir), _stages(ctx), rec, found, halt, stats)


# ---- prepare and revise

def _prepare(ctx, action):
    """start: the halt cleared and the gate started; check: the models table when fresh, then the plan."""
    if action.args["step"] == "check":
        stale = ctx.routing.stale() if action.args["fresh"] else None
        return {"models_stale": stale} if stale else {"plan_check": _plan_check(ctx)}
    if action.args["clear_halt"]:
        _save_halt(ctx, None)
    say(f"phase {os.path.basename(ctx.pdir)}: start")
    try:
        gated(ctx, "start", ctx.gate.start)  # every run: a resume adds new user edits
    except Halt as h:
        if isinstance(h.__cause__, Refused) and h.reason == "build-error":
            raise Halt("revise-failed", str(h.__cause__).strip()) from None
        raise
    return {}


def _revise(ctx, action):
    """The reviser on the phase, scoped to the action's stage, then the plan checked: {word, line, plan_check}."""
    args, sid = action.args, action.stage
    pair = (args.get("premium") and premium_pair(ctx)) or _review_pair(ctx)
    ask = {"label": args["what"], "kind": args["what"], "sid": sid, "extra": [f"- Problem: {args['problem']}"],
           "keep_briefs": False, "what": args["what"], "flags": {}}
    res = call(ctx, ask, pair)
    keep_handoff(res)
    if res["exit"] not in (0, 8):
        raise Halt("build-error", res["stderr"])
    record_charged(ctx, args["what"], pair, res, {})
    word = re.fullmatch(r"Result: (revised|unchanged)", res["line"])
    return {"word": word and word.group(1), "line": res["line"], "plan_check": word and _plan_check(ctx)}


def _plan_check(ctx):
    """The phase check's lines when it fails, else None."""
    phases = load_json(os.path.join(ctx.plan_dir, "plan.json"))["phases"]
    number = next(p["phase"] for p in phases if p["dir"] == os.path.basename(ctx.pdir))
    code, out = ctx.legacy.check_phase(ctx.plan_dir, ctx.top, number)
    return "\n".join(out) if code else None


def _review_pair(ctx):
    asked = request("review", {}, {}, ctx.routing.premium_cap())
    return gated(ctx, "route", ctx.routing.route, asked["role"], asked["needs"], asked)


# ---- build, gate and commit

def _build(ctx, action):
    """A build of the stage on its routed pair, its last failed try's patch named: {call}, or {tried_out} when the
    gate refuses the pair."""
    sid, args = action.stage, action.args
    if args["shelve"]:
        _shelve(ctx)
    patches = args["run"].get("patches", {})
    extra = [failed_patch_line(patches[sid])] if sid in patches else []
    brief = load_json(os.path.join(ctx.pdir, f"{sid}.json"))["brief"]
    pair = stage_pair(ctx, brief, call_inputs(ctx, sid, "build", extra)[0], {"up": args["up"], "down": args["down"]})
    # a ladder moved fewer steps than asked lands on a pair already tried, so can-try covers that too
    if not gated(ctx, "can-try", ctx.gate.can_try, sid, pair["model"], pair["effort"])[0]:
        return {"tried_out": True}
    say(f"stage {sid}: build")
    ask = {"label": f"build-{sid}", "kind": "build", "sid": sid, "extra": extra, "keep_briefs": True, "what": sid,
           "flags": {"fix": args["fix"]}}
    res = call(ctx, ask, pair)
    rest = {k: v for k, v in patches.items() if k != sid}
    flags = {"fix": args["fix"], "fix_tests": args["fix"]}
    return {"call": {**res, "pair": pair, "flags": flags}, "run": {**args["run"], "patches": rest}}


def _gate(ctx, action):
    """record: the build's try recorded and gated, {code, attempt}; reject: the accepted try rejected. A try the
    gate fails or rejects keeps its diff for the retry."""
    sid, args = action.stage, action.args
    res = args["call"] if args["op"] == "record" else args["run"]["try"]
    if args["op"] == "reject":
        gated(ctx, "reject", ctx.gate.reject, sid, args["why"])
        say(f"stage {sid}: rejected: {args['why']}")
        return {"run": _with_patch(ctx, args["run"], sid, res)}
    if not res["exit"] and _stages(ctx)[sid]["brief"]["checks"]:
        # shortcut: said when outside paths keep the gate from running the checks too; say it from the gate's
        # record when Gate.record reports whether it ran them
        say(f"stage {sid}: checks")
    logged = record_charged(ctx, sid, res["pair"], res, res["flags"])
    code = CODES[logged["result"]]
    committable = code == 0 and not res["edited"] and not res["line"].startswith("Result: stopped")
    if not committable:
        keep_handoff(res, True)
    run = {**args["run"], "try": {"folder": res["folder"]}}
    return {"code": code, "attempt": logged, "run": _with_patch(ctx, run, sid, res) if code == 1 else run}


def _commit(ctx, action):
    """The stage committed: {} or {refused: why not}."""
    sid, tried = action.stage, action.args["run"]["try"]
    try:
        sha = gated(ctx, "commit", ctx.gate.commit, sid, ctx.settings["subject_suffix"], ctx.settings["trailers"])
    except Halt as h:
        if h.reason == "brief-changed":
            raise
        keep_handoff(tried, True)
        return {"refused": last_line(str(h.__cause__))}
    keep_handoff(tried)
    say(f"stage {sid}: committed {sha}")
    return {}


def _with_patch(ctx, run, sid, res):
    """run with the try's failed.patch kept for the stage's retry: the paths it changed, before any restore."""
    kept = set(phase_record(ctx)["preexisting"])
    path = keep_patch(ctx, res["folder"], [p for p in ctx.git.changed_paths() if p not in kept])
    return {**run, "patches": {**run.get("patches", {}), sid: path}} if path else run


def _shelve(ctx):
    """Put every review file aside under the next free number and drop the findings entries, so the phase is reviewed
    again after the rebuild."""
    present = [n for n in NAMES.values() if os.path.isfile(os.path.join(ctx.pdir, n))]
    if not present:
        return
    n = 1 + max((int(m.group(1)) for m in map(REVIEW_FILE.fullmatch, os.listdir(ctx.pdir)) if m), default=0)
    for name in present:
        os.rename(os.path.join(ctx.pdir, name), os.path.join(ctx.pdir, f"{name[:-5]}-{n}.json"))
    path = os.path.join(ctx.pdir, "phase.json")
    doc = load_json(path)
    save_json(path, {**doc, "record": {**doc["record"], "findings": []}})


# ---- shared

def _save_halt(ctx, halt):
    """Write the halt, or None to clear it, into phase.json's record and render the plan again."""
    path = os.path.join(ctx.pdir, "phase.json")
    save_json(path, set_halt(load_json(path), halt, _utc(ctx.clock.now())))
    ctx.legacy.render_plan(ctx.plan_dir)


def _stages(ctx):
    names = sorted(filter(STAGE_FILE.fullmatch, os.listdir(ctx.pdir)),
                   key=lambda n: [int(x) for x in n[:-5].split(".")])
    return {n[:-5]: load_json(os.path.join(ctx.pdir, n)) for n in names}


def _utc(seconds):
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(seconds))


STEPS = {"prepare": _prepare, "revise": _revise, "build": _build, "gate": _gate, "commit": _commit}
