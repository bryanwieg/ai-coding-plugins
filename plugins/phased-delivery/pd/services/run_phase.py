import contextlib
import json
import os

from pd.data.files import load_json, save_json
from pd.data.records import set_halt
from pd.data.settings import load_settings
from pd.effects.commands import unrunnable
from pd.effects.sessions import close_config, open_config, sweep_configs
from pd.render.inputs import failed_patch_line, outline_lines, prompt_inputs, slice_line, unbuilt_lines
from pd.render.report import halt_lines, halted_line, report
from pd.rules.driver import State, next_action
from pd.rules.items import merged_answers, with_cover, without_unused_files
from pd.rules.load import needs
from pd.rules.plan import is_curator_phase, unbuilt_stages
from pd.rules.plan_entries import rejected_paths
from pd.rules.review import entry_key
from pd.rules.small_brief import driver_brief, is_small
from pd.rules.split import run_tool
from pd.services.brief_review import review_briefs
from pd.services.calls import (call, keep_handoff, keep_patch, premium_pair, prepare_needs, record_charged, reroute,
                               route, stage_pair)
from pd.services.carried import clear_rebuild, recover_rebuild
from pd.services.curate import curate_step
from pd.services.gate import Refused
from pd.services.inputs import call_inputs, conventions_line
from pd.services.load import dimensions
from pd.services.phase_tests import test_step
from pd.services.plan_check import draft_items, listed_items
from pd.services.review_fix import NAMES, carry, revise, shelve
from pd.services.run_context import (Halt, changed, claim, gated, last_line, list_for_brief, mark_left, phase_errors,
                                     phase_number, phase_record, plan_check, read_stages, restore, say, utc)
from pd.services.stage_review import review_stage
from pd.services.stats import work_report
from pd.services.suite import suite_step

from pd.services import planner_call as planner

LOCKED = ("revision", "title", "kind", "order", "files", "provides", "uses")  # the outline fields a brief keeps
KEPT = "failed-brief.json"  # in a gated brief call's folder: the brief that failed there, for an answers-only retry
DRIVER = {"model": "driver", "effort": "none"}  # the pair a driver-written brief's item answers record
CODES = {"accepted": 0, "failed": 1, "stopped": 3, "error": 4, "blocked": 6}  # build-check.py record's exit for its result


def run(ctx) -> int:
    """0 built, 10 halted. The report goes to stdout."""
    return configured(ctx, _loop)


def configured(ctx, loop, keeper=None):
    """loop(ctx) with ctx.models.config at the run's own <work>/claude-config, closed on every exit; first closes the
    folders crashed runs left. A keeper is called as keeper(ctx, None) once the config is open and as keeper(ctx, the
    loop's exit code) before it is removed; a loop that raises, or ends on a final halt that set ctx.final, gets no
    second call."""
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
            _close_saved(last)
            return _end(ctx, action)
        last = {"kind": action.kind, "stage": action.stage, **action.args, **_carry(ctx, action)}


def _close_saved(last):
    """A stage review that raised already closed its own saved baseline."""
    if last and not (last.get("halt") and last["kind"] == "stage-review"):
        for version in last.get("run", {}).get("saved", {}).values():
            version.baseline.close()


def _carry(ctx, action):
    """A Halt raised in the action is returned as {halt}."""
    args = action.args
    if args.get("say"):
        say(args["say"])
    if args.get("clean"):
        restore(ctx)
        mark_left(ctx)
    try:
        if action.kind == "review":
            clear_rebuild(ctx)
        found = STEPS.get(action.kind, carry)(ctx, action)
        mark_left(ctx)
    except Halt as h:
        where = {k: v for k, v in (("step", h.step), ("stage", h.stage)) if v}  # else the rules name them
        return {"halt": {"reason": h.reason, "detail": h.detail, "final": h.final, **where}}
    if action.kind == "finish" and args["step"] == "finish":
        say("finish: built")
    return found


def _end(ctx, action):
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
    """Returns exit 10. save() writes the halt into its record and lines_of() gives the report. A failed restore may
    leave records unreadable: then nothing is saved and the halt alone reported."""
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


def _prepare(ctx, action):
    """start gives {curator} for the curator's phase; check gives {models_stale} or {plan_check}."""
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
    base = phase_record(ctx).get("start_commit") or "HEAD"
    code, out, err = ctx.planning.relocate(ctx.plan_dir, phase_number(ctx), ctx.top, base)
    if code:
        raise Halt("revise-failed", "\n".join(out + err).strip())


def _revise(ctx, action):
    args, sid = action.args, action.stage
    pair = (args.get("premium") and premium_pair(ctx)) or _revise_pair(ctx, action)
    ask = {"label": args["what"], "kind": args["what"], "sid": sid, "extra": [f"- Problem: {args['problem']}"],
           "keep_briefs": False, "what": args["what"], "flags": {}}
    word, line = revise(ctx, ask, pair)
    return {"word": word, "line": line, "plan_check": word and plan_check(ctx)}


def _revise_pair(ctx, action):
    if action.args["what"] == "prepare":
        return route(ctx, "prepare", prepare_needs(ctx), {"work": phase_number(ctx)})
    return route(ctx, "revise", {}, {"work": f"{phase_number(ctx)}:{action.stage}"})


def _brief(ctx, action, picked=None):
    """{problems}, empty when the brief passed, or {questions}. picked is the pair of a brief taken again after a move.
    Items are listed with dimensions without by_driver on purpose: the mark comes last, see _union."""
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
    save_json(job["path"], job["outline"])  # before reroute, which may wait or halt
    return _brief(ctx, job["action"], _waited(ctx, lambda: reroute(ctx, res["label"], job["pair"], res["refusal"])))


def _waited(ctx, choose):
    """choose() may wait for a tool: the driver's own writes are marked before the wait, the user's edits claimed after
    it."""
    mark_left(ctx)
    pair = choose()
    claim(ctx)
    return pair


def _outline_block(ctx, sid, args):
    """Empty when the call resumes a session, which has these lines already."""
    if args["tries"] and args.get("after"):
        return []
    plan = load_json(os.path.join(ctx.plan_dir, "plan.json"))
    phase = load_json(os.path.join(ctx.pdir, "phase.json"))["brief"]
    stages = read_stages(ctx)
    return [slice_line(plan, phase_number(ctx)), *outline_lines(sid, stages, phase),
            *unbuilt_lines(unbuilt_stages(stages, sid))]


def _by_driver(ctx, sid, path):
    """Whether the driver wrote the stage's brief and it passed plan-check; else the stage file is as it was."""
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
    """On False the stage file may hold a brief that failed."""
    outline, command = job["outline"]["brief"], ctx.settings.get("test_command")
    # no items to answer yet: the checks and the rest of the brief, which name the items the brief adds
    first = driver_brief(outline, [], rules, command)
    if first is None or _write_brief(ctx, job, first):
        return False
    brief = driver_brief(outline, _union(ctx, job["path"]), rules, command)
    return brief is not None and not _write_brief(ctx, job, brief) and not phase_errors(ctx)


def _kept(after):
    """The brief that failed its gate in the call folder a retry resumes, None without one."""
    path = os.path.join(after, KEPT) if after else ""
    return load_json(path) if os.path.exists(path) else None


def _reanswered(ctx, job, kept, given):
    """A retry that returned item_answers alone: they replace the kept brief's own by id, so no draft and no items step
    are paid for again."""
    draft = {k: v for k, v in kept.items() if k != "item_answers"}
    problems = _write_brief(ctx, job, {**draft, "item_answers": []})
    if not problems:
        _union(ctx, job["path"])
        problems = _write_brief(ctx, job, {**draft, "item_answers": merged_answers(kept["item_answers"],
                                                                                 given["item_answers"])})
    return _brief_gated(ctx, job, problems or phase_errors(ctx))


def _ended(ctx, ask, res):
    """None for an accepted step; else {questions}, saved to questions.json, or {problems}."""
    if res["result"] == "questions":
        save_json(os.path.join(ctx.plan_dir, "questions.json"), {**{k: ask[k] for k in ("layer", "phase", "stage")},
                                                                 "questions": res["output"]["questions"]})
        return {"questions": True}
    if res["result"] == "files":
        return {"problems": list_for_brief(ctx, ask["stage"], res["output"]["files_request"])}
    if res["result"] != "accepted":
        msg = f"the brief call ended {res['result']}{rejected_paths(res['outside'], res['denied'])}"
        return {"problems": [{"file": "", "where": ask["stage"], "msg": msg}]}
    return None


def _drafted(ctx, job, res):
    """The draft is written ungated first, as it decides which items there are to answer, and gated once with the
    answers."""
    draft = res["output"]["brief"]
    problems = _write_brief(ctx, job, {**draft, "item_answers": []})
    items = [] if problems else _union(ctx, job["path"])
    if problems or not items:
        return _brief_gated(ctx, job, problems or phase_errors(ctx))
    from pd.services.plan_revise import amend_run  # not at the top: plan_revise imports this module
    amend_run(ctx.plan_dir, {"result": "drafted"})
    pair, asked = job["pair"], job["pair"]["asked"]
    choice = _waited(ctx, lambda: route(ctx, asked["role"], asked["needs"], {
        "work": asked["steps"]["work"], "up": 0, "pinned": pair["name"], "pin_from": "session"}, held=pair["tool"]))
    if choice["tool"] != pair["tool"]:
        save_json(job["path"], job["outline"])
        return _brief(ctx, job["action"], choice)
    job = {**job, "pair": {**pair, "split": choice["split"]}}
    ask = {**job["ask"], "step": "items", "after": res["folder"], "inputs": [
        "- Layer: brief", "- Step: items", *_bullets("- Items:", with_cover(items, draft.get("checks", [])))]}
    step = planner.planner_call(ctx, ask, job["pair"])
    if step["result"] == "moved":
        return _restarted(ctx, job, step)
    if step["result"] != "accepted":  # before _ended, which may add a file to it
        save_json(job["path"], job["outline"])  # every retry and rerun starts from the outline
    ended = _ended(ctx, ask, step)
    if ended:
        # a file request changed the outline, which only a new session is given again
        resumed = step if pair["tool"] == "codex" and step["own_session"] else job  # Codex ran it on the draft's thread
        return {**ended, "folder": None if step["result"] == "files" else resumed["folder"], "pair": job["pair"]}
    given, job = step["output"], {**job, "folder": step["folder"]}
    problems = _write_brief(ctx, job, {**given.get("brief", draft), "item_answers": given["item_answers"]})
    return _brief_gated(ctx, job, problems or phase_errors(ctx))


def _brief_gated(ctx, job, problems):
    """{problems, folder, pair}: the last accepted call's folder and pair, which a retry resumes."""
    if problems:
        failed = load_json(job["path"])["brief"]
        if "item_answers" in failed:  # a brief was written: a retry may answer its items alone
            save_json(os.path.join(job["folder"], KEPT), failed)
        save_json(job["path"], job["outline"])  # every retry and rerun starts from the outline
    else:
        _answer_items(job["path"], job["pair"])
    from pd.services.plan_revise import amend_run  # not at the top, as in _drafted
    amend_run(ctx.plan_dir, {"gate": problems, "result": "failed" if problems else "accepted"})
    return {"problems": problems, "folder": job["folder"], "pair": job["pair"]}


def _bullets(head, rows):
    return [head, *(f"  - {json.dumps(x)}" for x in rows)] if rows else []


def _list_items(ctx, path, dims):
    """Saved in the stage's record.items before the brief call, which may not change it."""
    s = load_json(path)
    items = listed_items(ctx.plan_dir, s["brief"], dims, load_settings(ctx.top, ctx.plan_dir)["check_rules"])
    save_json(path, {**s, "record": {**s["record"], "items": items}})
    return items


def _answer_items(path, pair):
    s = load_json(path)
    answers = {a["id"]: {k: v for k, v in a.items() if k != "id"} for a in s["brief"].get("item_answers", [])}
    items = [{**i, "answer": {**answers[i["id"]], "model": pair["model"], "effort": pair["effort"]}}
             for i in s["record"].get("items", [])]
    save_json(path, {**s, "record": {**s["record"], "items": items}})


def _union(ctx, path):
    """The listed items plus those the written draft adds, saved as the stage's record.items. dimensions is called
    without by_driver on purpose: the driver sets its mark only after the items are answered, so they are listed as for
    a model's brief and the brief also passes plan-check once the mark is taken off."""
    s = load_json(path)
    dims = dimensions(s["brief"], ctx.git, phase_record(ctx)["start_commit"])
    rules = load_settings(ctx.top, ctx.plan_dir)["check_rules"]
    items = draft_items(ctx.plan_dir, s["brief"], s["record"].get("items", []), dims, rules)
    save_json(path, {**s, "record": {**s["record"], "items": items}})
    return items


def _write_brief(ctx, job, brief):
    """The problems of an outline field or outcome test the brief changes; nothing is written then."""
    old = job["outline"]["brief"]
    # files is not in the brief's schema and kind is optional there: a locked field left out keeps the outline's
    brief = {**{k: old[k] for k in LOCKED if k in old}, **brief, "files": old["files"],
             "item_answers": without_unused_files(brief["item_answers"])}
    sid, file = job["ask"]["stage"], os.path.relpath(job["path"], ctx.plan_dir)
    changed_keys = [k for k in LOCKED if brief.get(k) != old.get(k)]
    lost = [t["test"] for t in old["tests"] if t not in brief.get("tests", [])]
    problems = [{"file": file, "where": f"{sid}/{k}", "msg": f"the brief changed the outline's {k}"}
                for k in changed_keys] + [{"file": file, "where": f"{sid}/tests", "msg": f"the brief changed the "
                                           f"outline's outcome test {t}"} for t in lost]
    if not problems:
        save_json(job["path"], {**load_json(job["path"]), "brief": brief})
    return problems


def _build(ctx, action):
    """{call, run}, or {tried_out} when the gate refuses the pair."""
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
    if faults := unrunnable(ctx.runner, ctx.top, stage["brief"]["checks"]):
        raise Halt("build-error", f"the gate cannot run stage {sid}'s checks: {'; '.join(faults)}").at("build", sid)
    say(f"stage {sid}: build")
    flags = {"fix": args["fix"], "fix_tests": [], "role": "builder"}  # no findings name a build's outside tests
    ask = {"label": f"build-{sid}", "kind": "build", "sid": sid, "extra": extra, "keep_briefs": True, "what": sid,
           "flags": flags, "prepared": prepared, "session": {"mode": "new"}}
    res = call(ctx, ask, pair)
    rest = {k: v for k, v in patches.items() if k != sid}
    return {"call": {**res, "flags": flags}, "run": {**args["run"], "patches": rest}}


def _gate(ctx, action):
    """A try the gate fails or rejects keeps its diff for the retry."""
    sid, args = action.stage, action.args
    if args["op"] == "reject":
        # a repaired build and its repair are both accepted: one left behind would use up its pair on a rerun
        for x in read_stages(ctx)[sid]["record"]["attempts"]:
            if x["result"] == "accepted" and not x["commit"]:
                gated("reject", ctx.gate.reject, sid, args["why"])
        say(f"stage {sid}: rejected after its checks passed: {args['why']}")
        res = args["run"].get("try")  # none after a restore, which calls no model
        if res:
            keep_handoff(ctx, res, True)
        return {"run": _with_patch(ctx, args["run"], sid, res) if res else args["run"]}
    res = args["call"]
    logged = record_charged(ctx, sid, res["pair"], res, res["flags"])
    code = CODES[logged["result"]]
    committable = code == 0 and not res["edited"] and (res["report"] or {}).get("result") == "done"
    if not committable:
        keep_handoff(ctx, res, True)
    run = {**args["run"], "try": {"folder": res["folder"]}}
    return {"code": code, "attempt": logged, "run": _with_patch(ctx, run, sid, res) if code in (1, 6) else run}


def _commit(ctx, action):
    """{} or {refused: why not}; a changed brief halts."""
    sid, tried = action.stage, action.args["run"].get("try")
    try:
        sha = gated("commit", ctx.gate.commit, sid, ctx.settings["subject_suffix"], ctx.settings["trailers"])
    except Halt as h:
        if h.reason == "brief-changed":
            raise
        if tried:
            keep_handoff(ctx, tried, True)
        return {"refused": last_line(str(h.__cause__))}
    if tried:
        keep_handoff(ctx, tried)
    say(f"stage {sid}: committed {sha}")
    return {}


def _stage_review(ctx, action):
    found = review_stage(ctx, action)
    if action.args["op"] == "restore":  # run["try"] is the rebuild's, not of the code to commit
        found["run"].pop("try", None)
    return found


def _with_patch(ctx, run, sid, res):
    """Call it before any restore, as the patch is the diff of the working tree."""
    path = keep_patch(ctx, res["folder"], changed(ctx))
    return {**run, "patches": {**run.get("patches", {}), sid: path}} if path else run


def _save_halt(ctx, halt, render=True):
    """halt None clears it."""
    path = os.path.join(ctx.pdir, "phase.json")
    save_json(path, set_halt(load_json(path), halt, utc(ctx.clock.now())))
    if render:
        ctx.planning.render_plan(ctx.plan_dir)


STEPS = {"prepare": _prepare, "brief": _brief, "revise": _revise, "build": _build, "gate": _gate, "commit": _commit,
         "tests": test_step, "curate": curate_step, "stage-review": _stage_review, "recover-rebuild": recover_rebuild,
         "suite": suite_step, "brief-review": review_briefs}
