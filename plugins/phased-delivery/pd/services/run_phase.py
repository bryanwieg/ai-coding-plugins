"""The driver's loop: reads a phase's state, asks pd.rules.driver for the next action and carries it out, as
run-phase.py's run did: prepare, revise, build, gate and commit here, review, fix and finish in review_fix."""

import contextlib
import json
import os

from pd.data.files import load_json, save_json
from pd.data.records import set_halt
from pd.data.settings import load_settings
from pd.effects.sessions import close_config, open_config, sweep_configs
from pd.render.inputs import failed_patch_line, outline_lines, prompt_inputs, slice_line, unbuilt_lines
from pd.render.report import halt_lines, halted_line, report
from pd.rules.driver import State, next_action
from pd.rules.items import merged_answers, with_cover
from pd.rules.load import needs
from pd.rules.plan import is_curator_phase, unbuilt_stages
from pd.rules.plan_entries import rejected_paths
from pd.rules.review import entry_key
from pd.rules.small_brief import driver_brief, is_small
from pd.rules.split import run_tool
from pd.services.calls import (call, keep_handoff, keep_patch, premium_pair, prepare_needs, record_charged, reroute,
                               route, stage_pair)
from pd.services.curate import curate_step
from pd.services.gate import Refused
from pd.services.inputs import call_inputs, conventions_line
from pd.services.load import dimensions
from pd.services.phase_tests import test_step
from pd.services.plan_check import draft_items, listed_items
from pd.services.review_fix import NAMES, carry, revise, shelve
from pd.services.run_context import (Halt, changed, claim, gated, last_line, mark_left, phase_number, phase_record,
                                     plan_check, read_stages, restore, say, utc)
from pd.services.stats import work_report

# a module import: planner_call imports this module's load_json, so a name import here would be circular
from pd.services import planner_call as planner

LOCKED = ("revision", "title", "kind", "order", "files", "provides", "uses")  # D10: the outline fields a brief keeps
KEPT = "failed-brief.json"  # in a gated brief call's folder: the brief that failed there, for an answers-only retry
DRIVER = {"model": "driver", "effort": "none"}  # D4: the pair a driver-written brief's item answers record
CODES = {"accepted": 0, "failed": 1, "stopped": 3, "error": 4, "blocked": 6}  # build-check.py record's exit for its result


def run(ctx) -> int:
    """Builds ctx's phase (run_context.context's); 0 built, 10 halted. The report goes to stdout. Its claude calls
    run in the run's own config folder."""
    return configured(ctx, _loop)


def configured(ctx, loop, keeper=None):
    """loop(ctx) with ctx.models.config at the run's own <work>/claude-config, closed on every exit, after closing
    the folders crashed runs left under the plan's runs/ folder. A keeper is called as keeper(ctx, None) once the
    config is open and as keeper(ctx, the loop's exit code) before it is removed; a loop that raises, or ends on a
    final halt that set ctx.final, gets no second call."""
    sweep_configs(os.path.join(ctx.plan_dir, "runs"))
    folder = open_config(ctx.work)
    ctx.models.config = folder
    ctx.final = False
    try:
        if keeper:
            keeper(ctx, None)
        code = loop(ctx)
        if keeper and not ctx.final:
            keeper(ctx, code)
        return code
    finally:
        close_config(folder)


def _loop(ctx):
    last = None
    while True:
        halted = last and last.get("halt")  # decided from last alone: after a final halt a record may be unreadable
        phase = {} if halted else load_json(os.path.join(ctx.pdir, "phase.json"))
        action = next_action(State(phase, {} if halted else read_stages(ctx), last, ctx.settings, utc(ctx.clock.now())))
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
        mark_left(ctx)
    try:
        found = STEPS.get(action.kind, carry)(ctx, action)
        mark_left(ctx)
    except Halt as h:
        where = {k: v for k, v in (("step", h.step), ("stage", h.stage)) if v}  # else the rules name them
        return {"halt": {"reason": h.reason, "detail": h.detail, "final": h.final, **where}}
    if action.kind == "finish" and args["step"] == "finish":
        say("finish: built")
    return found


def _end(ctx, action):
    """Write the halt action's halt, or none for a report, then print the report: the run's exit."""
    a = action.args
    halt = {"step": a["step"], "stage": action.stage, "reason": a["reason"], "detail": a["detail"],
            "next": a["next"]} if action.kind == "halt" else None
    if a.get("final"):  # no restore and no rendering
        return end_final(halt, lambda: _save_halt(ctx, halt, False), lambda: _report(ctx, halt))
    if halt and halt["step"] in ("build", "fix", "curate"):
        restore(ctx)  # a rerun starts from a clean tree
    if halt:
        _save_halt(ctx, halt)
        say(halted_line(halt))
    print("\n".join(_report(ctx, halt)))
    return 10 if halt else 0


def end_final(halt: dict, save, lines_of) -> int:
    """End a driver on a final halt, with exit 10: the feed gives it, save() writes it into its record and lines_of()
    is the report. A failed restore may leave records unreadable: then nothing is saved and the halt alone reported."""
    say(f"{halted_line(halt)}: {halt['detail']}")
    with contextlib.suppress(Exception):
        save()
    lines = halt_lines(halt)
    with contextlib.suppress(Exception):
        lines = lines_of()
    print("\n".join(lines))
    return 10


def _report(ctx, halt):
    rec = phase_record(ctx)
    # the record has findings only for review files that passed their checks; each entry is read from its own
    found = [load_json(os.path.join(ctx.pdir, NAMES[entry_key(x)[:2]]))["findings"][x["index"]]
             for x in rec.get("findings", [])]
    stats = None if halt else work_report(ctx.top, f"{rec['start_commit']}..HEAD")[0]
    return [f"Phase {os.path.basename(ctx.pdir)}", *report(read_stages(ctx), rec, found, halt, stats)]


# ---- prepare and revise

def _prepare(ctx, action):
    """start: the halt cleared, the gate started, {curator} for the curator's phase; check: the models table, the plan."""
    if action.args["step"] == "check":
        stale = ctx.routing.stale() if action.args["fresh"] else None
        return {"models_stale": stale} if stale else {"plan_check": plan_check(ctx)}
    if action.args["clear_halt"]:
        _save_halt(ctx, None)
    say(f"phase {os.path.basename(ctx.pdir)}: start")
    if not any(s["record"].get("attempts") for s in read_stages(ctx).values()):
        _relocate(ctx)
    try:
        gated("start", ctx.gate.start)  # every run: a resume adds new user edits
    except Halt as h:
        if isinstance(h.__cause__, Refused) and h.reason == "build-error":
            raise Halt("revise-failed", str(h.__cause__).strip()) from None
        raise
    phases = load_json(os.path.join(ctx.plan_dir, "plan.json"))["phases"]
    entry = next(p for p in phases if p["dir"] == os.path.basename(ctx.pdir))
    return {"curator": True} if is_curator_phase(entry, read_stages(ctx)) else {}


def _relocate(ctx):
    """Rewrite the moved citations of the phase's stages, from its start commit, else HEAD."""
    base = phase_record(ctx).get("start_commit") or "HEAD"
    code, out, err = ctx.planning.relocate(ctx.plan_dir, phase_number(ctx), ctx.top, base)
    if code:
        raise Halt("revise-failed", "\n".join(out + err).strip())


def _revise(ctx, action):
    """The reviser on the phase, scoped to the action's stage, then the plan checked: {word, line, plan_check}."""
    args, sid = action.args, action.stage
    pair = (args.get("premium") and premium_pair(ctx)) or _revise_pair(ctx, action)
    ask = {"label": args["what"], "kind": args["what"], "sid": sid, "extra": [f"- Problem: {args['problem']}"],
           "keep_briefs": False, "what": args["what"], "flags": {}}
    word, line = revise(ctx, ask, pair)
    return {"word": word, "line": line, "plan_check": word and plan_check(ctx)}


def _revise_pair(ctx, action):
    """Prepare on the phase's highest needs; every revise on the revise tier."""
    if action.args["what"] == "prepare":
        return route(ctx, "prepare", prepare_needs(ctx), {"work": phase_number(ctx)})
    return route(ctx, "revise", {}, {"work": f"{phase_number(ctx)}:{action.stage}"})


# ---- briefs

def _brief(ctx, action, picked=None):
    """The brief of the action's outline stage, written by the driver for a small stage's first try (D2), else by the
    level-3 planning call, and the phase checked: {problems}, none when the brief passed, or {questions}. Items are
    listed with dimensions without by_driver on purpose (D7): the mark comes last, see _union."""
    sid, args, work = action.stage, action.args, f"{phase_number(ctx)}:{action.stage}"
    if picked:
        args = {**args, "after": None}
    path = os.path.join(ctx.pdir, f"{sid}.json")
    dims = dimensions(load_json(path)["brief"], ctx.git, phase_record(ctx)["start_commit"])
    items = _list_items(ctx, path, dims)
    if not picked and not args["tries"] and _by_driver(ctx, sid, path):
        return {"problems": []}
    previous = args.get("pair")
    pair = picked or _waited(ctx, lambda: route(ctx, "brief", needs(dims), {"up": args["up"], "work": work},
                                                held=run_tool(previous) if previous else None))
    args = {**args, "after": args.get("after") if not previous or run_tool(previous) == pair["tool"] else None}
    say(f"brief {sid}: role brief, up {args['up']}, {pair['name']}: {pair['why']}")
    kept = _kept(args.get("after")) if args["tries"] else None
    items = with_cover(items, kept["checks"]) if kept else items  # the outline has no checks to cover with yet
    lines = ["- Layer: brief", f"- Phase: {phase_number(ctx)}", f"- Stage: {sid}", f"- Plan folder: `{ctx.plan_dir}`",
             *_outline_block(ctx, sid, args), f"- Stage file: `{path}`", *conventions_line(ctx.top),
             *_bullets("- Items:", items), *_bullets("- Plan-check problems:", args["problems"])]
    again = {"step": "retry", "after": args.get("after"), "kept": bool(kept)} if args["tries"] else {}
    ask = {"layer": "brief", "phase": phase_number(ctx), "stage": sid, "inputs": lines, **again}
    job = {"ask": ask, "pair": pair, "path": path, "outline": load_json(path), "folder": None, "action": action}
    return _called(ctx, job, kept)


def _called(ctx, job, kept):
    """The brief's first call of an exchange and what follows it, as _brief returns it."""
    ask = job["ask"]
    res = planner.planner_call(ctx, ask, job["pair"])
    if res["result"] == "moved":
        return _restarted(ctx, job, res)
    ended = _ended(ctx, ask, res)
    if ended:
        return {**ended, "folder": None, "pair": job["pair"]}
    job = {**job, "folder": res["folder"]}
    return _drafted(ctx, job, res) if "brief" in res["output"] else _reanswered(ctx, job, kept, res["output"])


def _restarted(ctx, job, res):
    """The brief taken again from the stage's outline on the pair reroute gives for the refused call's work."""
    save_json(job["path"], job["outline"])  # before reroute, which may wait or halt
    return _brief(ctx, job["action"], _waited(ctx, lambda: reroute(ctx, res["label"], job["pair"], res["refusal"])))


def _waited(ctx, choose):
    """choose()'s pair, which may wait for a tool: the driver's own writes marked before the wait, the user's edits
    claimed after it."""
    mark_left(ctx)
    pair = choose()
    claim(ctx)
    return pair


def _outline_block(ctx, sid, args):
    """The plan slice, stage outline, phase brief and other stages lines of a brief call that starts a session."""
    if args["tries"] and args.get("after"):
        return []
    plan = load_json(os.path.join(ctx.plan_dir, "plan.json"))
    phase = load_json(os.path.join(ctx.pdir, "phase.json"))["brief"]
    stages = read_stages(ctx)
    return [slice_line(plan, phase_number(ctx)), *outline_lines(sid, stages, phase),
            *unbuilt_lines(unbuilt_stages(stages, sid))]


def _by_driver(ctx, sid, path):
    """D2: True when driver_briefs is on, the outline stage at path is small and the driver wrote its brief, which
    passed plan-check of the phase; else the stage file as it was and False, for the brief call."""
    s = load_json(path)
    settings = load_settings(ctx.top, ctx.plan_dir)
    if not (settings["driver_briefs"] and is_small(s["brief"])):
        return False
    if not _driver_written(ctx, {"ask": {"stage": sid}, "path": path, "outline": s}, settings["check_rules"]):
        save_json(path, s)
        say(f"brief {sid}: driver brief failed plan-check, brief call")
        return False
    _answer_items(path, DRIVER)
    done = load_json(path)
    save_json(path, {**done, "record": {**done["record"], "brief_by": "driver"}})
    say(f"brief {sid}: written by the driver")
    return True


def _driver_written(ctx, job, rules):
    """Whether driver_brief answers the listed items and those its written brief adds, and that brief, written with
    their answers, passes plan-check of the phase."""
    outline, command = job["outline"]["brief"], ctx.settings.get("test_command")
    # no items to answer yet: the checks and the rest of the brief, which name the items the brief adds
    first = driver_brief(outline, [], rules, command)
    if first is None or _write_brief(ctx, job, first):
        return False
    brief = driver_brief(outline, _union(ctx, job["path"]), rules, command)
    return brief is not None and not _write_brief(ctx, job, brief) and not _phase_errors(ctx)


def _kept(after):
    """The brief that failed its gate in the call folder a retry resumes, None without one."""
    path = os.path.join(after, KEPT) if after else ""
    return load_json(path) if os.path.exists(path) else None


def _reanswered(ctx, job, kept, given):
    """A retry that returned item_answers alone: the kept brief written again with those answers replacing its own
    by id, and gated; no draft and no items step are paid for again."""
    draft = {k: v for k, v in kept.items() if k != "item_answers"}
    problems = _write_brief(ctx, job, {**draft, "item_answers": []})
    if not problems:
        _union(ctx, job["path"])
        problems = _write_brief(ctx, job, {**draft, "item_answers": merged_answers(kept["item_answers"],
                                                                                 given["item_answers"])})
    return _brief_gated(ctx, job, problems or _phase_errors(ctx))


def _ended(ctx, ask, res):
    """None for an accepted step; else {questions}, saved to questions.json, or {problems} naming how it ended."""
    if res["result"] == "questions":
        save_json(os.path.join(ctx.plan_dir, "questions.json"), {**{k: ask[k] for k in ("layer", "phase", "stage")},
                                                                 "questions": res["output"]["questions"]})
        return {"questions": True}
    if res["result"] != "accepted":
        msg = f"the brief call ended {res['result']}{rejected_paths(res['outside'], res['denied'])}"
        return {"problems": [{"file": "", "where": ask["stage"], "msg": msg}]}
    return None


def _drafted(ctx, job, res):
    """D5: write the draft ungated with item_answers []; with items in its union, mark it drafted and fork the items
    step from its folder, then write its brief, when it returns one, with its item_answers. Then gate it once."""
    draft = res["output"]["brief"]
    problems = _write_brief(ctx, job, {**draft, "item_answers": []})
    items = [] if problems else _union(ctx, job["path"])
    if problems or not items:
        return _brief_gated(ctx, job, problems or _phase_errors(ctx))
    from pd.services.plan_revise import amend_run  # not at the top: plan_revise imports this module
    amend_run(ctx.plan_dir, {"result": "drafted"})
    pair, asked = job["pair"], job["pair"]["asked"]
    choice = _waited(ctx, lambda: route(ctx, asked["role"], asked["needs"], {
        "work": asked["steps"]["work"], "up": 0, "pinned": pair["name"], "pin_from": "session"}, held=pair["tool"]))
    if choice["tool"] != pair["tool"]:
        save_json(job["path"], job["outline"])
        return _brief(ctx, job["action"], choice)
    job = {**job, "pair": {**pair, "split": choice["split"]}}
    listed = with_cover(items, draft.get("checks", []))
    ask = {**job["ask"], "inputs": ["- Layer: brief", "- Step: items", *_bullets("- Items:", listed)], "step": "items",
           "after": res["folder"]}
    step = planner.planner_call(ctx, ask, job["pair"])
    if step["result"] == "moved":
        return _restarted(ctx, job, step)
    ended = _ended(ctx, ask, step)
    if ended:
        save_json(job["path"], job["outline"])  # every retry and rerun starts from the outline
        return {**ended, "folder": job["folder"], "pair": job["pair"]}
    given, job = step["output"], {**job, "folder": step["folder"]}
    problems = _write_brief(ctx, job, {**given.get("brief", draft), "item_answers": given["item_answers"]})
    return _brief_gated(ctx, job, problems or _phase_errors(ctx))


def _brief_gated(ctx, job, problems):
    """The gated step's run amended with problems: the outline put back on any, else the items answered;
    {problems, folder, pair}: the last accepted call's folder and pair, which a retry resumes."""
    if problems:
        failed = load_json(job["path"])["brief"]
        if "item_answers" in failed:  # a brief was written: a retry may answer its items alone
            save_json(os.path.join(job["folder"], KEPT), failed)
        save_json(job["path"], job["outline"])  # every retry and rerun starts from the outline, not a brief that failed
    else:
        _answer_items(job["path"], job["pair"])
    from pd.services.plan_revise import amend_run  # not at the top, as in _drafted
    amend_run(ctx.plan_dir, {"gate": problems, "result": "failed" if problems else "accepted"})
    return {"problems": problems, "folder": job["folder"], "pair": job["pair"]}


def _bullets(head, rows):
    """The input line head with one JSON bullet per row: the listed items, or the earlier tries' problems for a
    retry; none without rows."""
    return [head, *(f"  - {json.dumps(x)}" for x in rows)] if rows else []


def _list_items(ctx, path, dims):
    """The outline stage's items at dims, saved in its record.items before the brief call, which may not change it."""
    s = load_json(path)
    items = listed_items(ctx.plan_dir, s["brief"], dims, load_settings(ctx.top, ctx.plan_dir)["check_rules"])
    save_json(path, {**s, "record": {**s["record"], "items": items}})
    return items


def _answer_items(path, pair):
    """Each of record.items with its accepted item_answers entry less id, plus the brief call's model and effort."""
    s = load_json(path)
    answers = {a["id"]: {k: v for k, v in a.items() if k != "id"} for a in s["brief"].get("item_answers", [])}
    items = [{**i, "answer": {**answers[i["id"]], "model": pair["model"], "effort": pair["effort"]}}
             for i in s["record"].get("items", [])]
    save_json(path, {**s, "record": {**s["record"], "items": items}})


def _union(ctx, path):
    """D5: the listed items plus those the written draft adds, numbered after them as the brief gate numbers them,
    saved as the stage's record.items. dimensions is called without by_driver on purpose (D7): the driver sets its
    mark only after the items are answered, so they are listed as for a model's brief and the brief also passes
    plan-check once the mark is taken off."""
    s = load_json(path)
    dims = dimensions(s["brief"], ctx.git, phase_record(ctx)["start_commit"])
    rules = load_settings(ctx.top, ctx.plan_dir)["check_rules"]
    items = draft_items(ctx.plan_dir, s["brief"], s["record"].get("items", []), dims, rules)
    save_json(path, {**s, "record": {**s["record"], "items": items}})
    return items


def _write_brief(ctx, job, brief):
    """Write brief over the stage file at job's path, ungated; the problems of an outline field or outcome test it
    changes, nothing written then."""
    old = job["outline"]["brief"]
    # files is not in the brief's schema and kind is optional there: a locked field left out keeps the outline's
    brief = {**{k: old[k] for k in LOCKED if k in old}, **brief, "files": old["files"]}
    sid, file = job["ask"]["stage"], os.path.relpath(job["path"], ctx.plan_dir)
    changed_keys = [k for k in LOCKED if brief.get(k) != old.get(k)]
    lost = [t["test"] for t in old["tests"] if t not in brief.get("tests", [])]
    problems = [{"file": file, "where": f"{sid}/{k}", "msg": f"the brief changed the outline's {k}"}
                for k in changed_keys] + [{"file": file, "where": f"{sid}/tests", "msg": f"the brief changed the "
                                           f"outline's outcome test {t}"} for t in lost]
    if not problems:
        save_json(job["path"], {**load_json(job["path"]), "brief": brief})
    return problems


def _phase_errors(ctx):
    """The errors of plan-check of the phase."""
    code, out = ctx.planning.check_phase(ctx.plan_dir, ctx.top, phase_number(ctx))
    if code != 1:  # 2: the plan could not be read, its lines plain text
        return [{"file": "", "where": "plan-check", "msg": x} for x in out] if code else []
    return [x for x in map(json.loads, out[:-1]) if x["level"] == "error"]


# ---- build, gate and commit

def _build(ctx, action):
    """A build of the stage on its routed pair, its last failed try's patch named: {call}, or {tried_out} when the
    gate refuses the pair."""
    sid, args = action.stage, action.args
    if args["shelve"]:
        shelve(ctx, {p for p, _ in NAMES})
    patches = args["run"].get("patches", {})
    extra = [failed_patch_line(patches[sid])] if sid in patches else []
    stage = load_json(os.path.join(ctx.pdir, f"{sid}.json"))
    prepared = call_inputs(ctx, sid, "build", extra)
    pins = ctx.settings.get("stage_pairs", {})
    steps = {"up": args["up"], "down": args["down"], **({"pinned": pins[sid]} if sid in pins else {})}
    pair = stage_pair(ctx, sid, stage, prompt_inputs(prepared, "build", sid)[0], steps)
    # a ladder moved fewer steps than asked lands on a pair already tried, so can-try covers that too
    if not gated("can-try", ctx.gate.can_try, sid, pair["model"], pair["effort"])[0]:
        return {"tried_out": True}
    say(f"stage {sid}: build")
    flags = {"fix": args["fix"], "fix_tests": [], "role": "builder"}  # no findings name a build's outside tests
    ask = {"label": f"build-{sid}", "kind": "build", "sid": sid, "extra": extra, "keep_briefs": True, "what": sid,
           "flags": flags, "prepared": prepared, "session": {"mode": "new"}}
    res = call(ctx, ask, pair)
    rest = {k: v for k, v in patches.items() if k != sid}
    return {"call": {**res, "flags": flags}, "run": {**args["run"], "patches": rest}}


def _gate(ctx, action):
    """record: the build's try recorded and gated, {code, attempt}; reject: the accepted try rejected. A try the
    gate fails or rejects keeps its diff for the retry."""
    sid, args = action.stage, action.args
    res = args["call"] if args["op"] == "record" else args["run"]["try"]
    if args["op"] == "reject":
        gated("reject", ctx.gate.reject, sid, args["why"])
        say(f"stage {sid}: rejected after its checks passed: {args['why']}")
        return {"run": _with_patch(ctx, args["run"], sid, res)}
    logged = record_charged(ctx, sid, res["pair"], res, res["flags"])
    code = CODES[logged["result"]]
    committable = code == 0 and not res["edited"] and (res["report"] or {}).get("result") == "done"
    if not committable:
        keep_handoff(ctx, res, True)
    run = {**args["run"], "try": {"folder": res["folder"]}}
    return {"code": code, "attempt": logged, "run": _with_patch(ctx, run, sid, res) if code in (1, 6) else run}


def _commit(ctx, action):
    """The stage committed: {} or {refused: why not}."""
    sid, tried = action.stage, action.args["run"]["try"]
    try:
        sha = gated("commit", ctx.gate.commit, sid, ctx.settings["subject_suffix"], ctx.settings["trailers"])
    except Halt as h:
        if h.reason == "brief-changed":
            raise
        keep_handoff(ctx, tried, True)
        return {"refused": last_line(str(h.__cause__))}
    keep_handoff(ctx, tried)
    say(f"stage {sid}: committed {sha}")
    return {}


def _with_patch(ctx, run, sid, res):
    """run with the try's failed.patch kept for the stage's retry: the paths it changed, before any restore."""
    path = keep_patch(ctx, res["folder"], changed(ctx))
    return {**run, "patches": {**run.get("patches", {}), sid: path}} if path else run


# ---- shared

def _save_halt(ctx, halt, render=True):
    """Write the halt, or None to clear it, into phase.json's record and, with render, render the plan again."""
    path = os.path.join(ctx.pdir, "phase.json")
    save_json(path, set_halt(load_json(path), halt, utc(ctx.clock.now())))
    if render:
        ctx.planning.render_plan(ctx.plan_dir)


STEPS = {"prepare": _prepare, "brief": _brief, "revise": _revise, "build": _build, "gate": _gate, "commit": _commit,
         "tests": test_step, "curate": curate_step}
