"""The plan driver's loop: read the plan folder's state, take the next planning step, until the plan is done or a
step halts. Each call's output is written by the driver and gated with plan-check."""

import json
import os
import sys

from pd.data.plan import SCHEMAS, stage_names
from pd.effects.sessions import copy_in, copy_out, last_ids, remove_kept, sweep_kept
from pd.render.feed import feed_label
from pd.render.inputs import slice_line
from pd.render.planning import planning_report
from pd.rules.load import MIDPOINTS, band, modules, needs
from pd.rules.mode import QUICK_PHASES, QUICK_STAGES
from pd.rules.plan import derived_depends
from pd.rules.plan_driver import PlanState, next_plan_action, unlisted_problems
from pd.rules.plan_entries import NOTE
from pd.rules.split import run_tool
from pd.rules.stage_checks import PLAN_IDS
from pd.rules.tiers import PLAN_NEEDS
from pd.services.calls import route
from pd.services.inputs import conventions_line
from pd.services.load import context_lines
from pd.services.plan_check import check, check_outline_phase, check_plan
from pd.services.plan_revise import amend_run, answer_lines, answered, call_args, plan_docs, reviewed
from pd.services.plan_sessions import (changed_input, phase_stages, plan_hashes, read_json, read_planning,
                                       resumable, stamp_runs)
from pd.services.planner_call import LAYER_ROLES, planner_call
from pd.services.readers import plan_readers
from pd.services.run_context import Halt, gated, plan_rel, say, utc
from pd.services.run_phase import configured, load_json, save_json, set_halt

PLANNED, HALTED = 0, 10
KEPT_SECONDS = 3600  # D10: a kept session older than this is removed when a run starts
PINS = {"plan": "plan_pair", "outline": "outline_pair", "architecture": "review_pair"}  # build.json's pins
REVIEWS = ("architecture", "outline-review")
CHANGE_BANDS = (500, 1500)  # D5: an outline's thinking from its planned change lines
THINKING = (0, 1, 3)  # the need of each band: 1500 or more lines take a high-effort row
READER_FILE = {"action": "edit", "lines": "under 30"}  # D8: how an affected reader joins its phase's files
STORED = [f"skills/{SCHEMAS[k]}" for k in ("plan", "phase", "stage")]  # the formats the plan folder's files are in


def run(ctx) -> int:
    """Plan ctx.plan_dir: the exit status, PLANNED or HALTED; the planning report is printed on stdout. Its
    claude calls run in the run's own config folder."""
    return configured(ctx, _loop, _keeper)


def _keeper(ctx, code):
    """Kept layer sessions: at the start drop those over an hour old and copy the rest into the config; at the end
    keep exactly the layers' last sessions after a halt or a quick exit 0, none after a full exit 0."""
    kept, now = os.path.join(ctx.plan_dir, "runs", "sessions"), ctx.clock.now()
    if code is None:
        sweep_kept(kept, now, KEPT_SECONDS)
        copy_in(kept, ctx.models.config)
        return
    remove_kept(kept)
    if code == HALTED or ctx.args.size == "quick":
        copy_out(ctx.models.config, kept, last_ids(ctx.plan_dir, read_planning(ctx.plan_dir)["runs"]))


def _loop(ctx):
    if (read_json(ctx.plan_dir, "planning.json") or {}).get("halt"):
        _save_halt(ctx, None)  # a rerun means the session has handled the halt
    plan = read_json(ctx.plan_dir, "plan.json")
    if plan and plan["size"]["verdict"] != ctx.args.size:  # a rerun at another size, as after a rescore
        save_json(os.path.join(ctx.plan_dir, "plan.json"), _sized(plan, ctx.args.size))
    last = None
    while True:
        action = next_plan_action(_state(ctx, last))
        if action.kind == "halt" or action.args.get("step") == "report":
            return _end(ctx, action)
        last = {"kind": action.kind, **action.args, **_carry(ctx, action)}


def _state(ctx, last):
    plan = read_json(ctx.plan_dir, "plan.json")
    return PlanState(plan, phase_stages(ctx.plan_dir, plan), read_planning(ctx.plan_dir), last, ctx.args.size,
                     ctx.settings, ctx.clock.now(), plan_hashes(ctx.plan_dir, plan_docs(ctx)))


def _carry(ctx, action):
    """What carrying out action found, a Halt raised in it as {halt}."""
    try:
        found = _final_check(ctx) if action.kind == "finish" else _call(ctx, action)
    except Halt as h:
        return {"halt": {"reason": h.reason, "detail": h.detail}}
    return found


def _call(ctx, action):
    """One planning call of action's layer, its output written and gated; its outcome for the next decision, with
    the pair it ran on. Each run it appended is stamped once the step's writes are done, a halted one's too."""
    a, held = call_args(ctx, action.args), len(read_planning(ctx.plan_dir)["runs"])
    pair = _pair(ctx, a)
    try:
        return {**_step(ctx, a, pair), "pair": pair}
    finally:
        stamp_runs(ctx.plan_dir, plan_docs(ctx), held, a.get("step_up"))


def _step(ctx, a, pair):
    """The call of action args a at pair, its output written and gated: its outcome. A retry is step retry, a check
    step check; a call resumes its layer session when the transcript is there, else starts a new one."""
    layer, phase = a["layer"], a["phase"]
    other_tool = "resume" in a and run_tool(a["resume"]) != pair["tool"]
    after = None if other_tool else resumable(ctx.plan_dir, ctx.models.config, a)
    step = a.get("step") or ("retry" if a.get("retry") else "draft")
    resumed = {"after": after, "resume": True} if after else {}
    ask = {"layer": layer, "phase": phase, "stage": None, "inputs": _inputs(ctx, a, after), "step": step, **resumed}
    res = planner_call(ctx, ask, pair)
    found, out = _found(res), res["output"]
    if res["result"] == "files":
        return _requested(ctx, phase, res)
    if res["result"] != "accepted":
        return found
    if layer in REVIEWS:
        stored = reviewed(ctx, a, out)
        if layer == "outline-review":
            _renote(ctx, phase)
        return {**found, **stored}
    a = {**a, "other_tool": other_tool}
    if layer == "plan":
        return answered(ctx, a, after, res, _plan_steps(ctx, {"pair": pair, "findings": a.get("findings") or []}, res))
    return answered(ctx, a, after, res, _outline_steps(ctx, {"phase": phase, "pair": pair}, res))


def _requested(ctx, phase, res):
    """The outcome of res, an outline's files request, recorded on its run: the driver lists each path in phase's
    files in plan.json itself, and the outcome is listed. A plan that then fails its own check is put back, and the
    requests are plan findings a plan revise lists."""
    asked = res["output"]["files_request"]
    findings = [{"type": "files-request", "when": "plan", "phase": phase, "stage": None, "files": [x["path"]],
                 "evidence": x["why"], "recommendation": f"List {x['path']} in the files of phase {phase}."}
                for x in asked]
    listed = _list_files(ctx, phase, asked)
    amend_run(ctx.plan_dir, {"findings": findings, "listed": listed})
    return {**_found(res), "findings": findings, "listed": listed}


def _list_files(ctx, phase, asked):
    """Add each asked path phase's files lack to them in plan.json: True when that plan passes its own check, else
    plan.json is as it was."""
    path = os.path.join(ctx.plan_dir, "plan.json")
    held = load_json(path)
    save_json(path, {**held, "phases": [_with_asked(ph, asked) if ph["phase"] == phase else ph
                                        for ph in held["phases"]]})
    if not _plan_errors(ctx, []):
        return True
    save_json(path, held)
    return False


def _with_asked(ph, asked):
    have = {f["path"] for f in ph.get("files", [])}
    new = {x["path"]: {k: x[k] for k in ("path", "action", "lines")} for x in asked if x["path"] not in have}
    return {**ph, "files": [*ph.get("files", []), *new.values()]}


def _found(res):
    """A call's outcome for the next decision: its result, its outside and denied paths, its folder and its own
    session id, which a retry resumes, and, when it asked, its questions."""
    asked = {"questions": res["output"]["questions"]} if res["result"] == "questions" else {}
    return {"result": res["result"], "outside": res["outside"], "denied": res["denied"],
            "folder": res["folder"], "session": res["own_session"], **asked}


def _judged(ctx, found, problems):
    """found accepted or failed by the gate's problems, recorded on the last run."""
    outcome = "failed" if problems else "accepted"
    amend_run(ctx.plan_dir, {"gate": problems, "result": outcome})
    return {**found, "result": outcome, "problems": problems}


def _plan_steps(ctx, call, res):
    """D5: write the plan draft and its readers; with readers unanswered, mark the draft drafted and fork an items
    step listing them, whose answers (and plan, when it returns one) are written. Then gate the plan once, a revise
    after call's plan findings also on listing each path they need."""
    pair, findings, out = call["pair"], call["findings"], res["output"]
    answers = out.get("reader_answers", [])
    readers = _write_plan(ctx, out["plan"], answers)
    answered = {x["id"] for x in answers}
    asked = [r for r in readers if r["id"] not in answered]
    if not asked:
        return _judged(ctx, _found(res), _plan_errors(ctx, findings))
    amend_run(ctx.plan_dir, {"result": "drafted"})
    items = planner_call(ctx, _items_ask("plan", None, asked, res["folder"]), pair)
    if items["result"] != "accepted":
        return _found(items)
    given = items["output"]
    _write_plan(ctx, given.get("plan", out["plan"]), [*answers, *given["reader_answers"]])
    return _judged(ctx, _found(items), _plan_errors(ctx, findings))


def _outline_steps(ctx, call, res):
    """D5: write the outline draft of call's phase ungated; with routing candidates it leaves open, mark the draft
    drafted and fork an items step at call's pair listing them, then write its outline, when it returns one, with its
    answers. Then gate the outline once."""
    phase, out = call["phase"], res["output"]
    _write_outline(ctx, phase, out)
    listed = _outline_check(ctx, phase)
    if not listed.items:
        return _judged(ctx, _found(res), _errors(listed))
    amend_run(ctx.plan_dir, {"result": "drafted"})
    items = planner_call(ctx, _items_ask("outline", phase, listed.items, res["folder"]), call["pair"])
    if items["result"] != "accepted":
        return _found(items)
    given = items["output"]
    _write_outline(ctx, phase, _with_answers({**out, **given}, given["answers"], listed.items))
    return _judged(ctx, _found(items), _errors(_outline_check(ctx, phase)))


def _items_ask(layer, phase, items, after):
    """The ask of layer's items step listing items, forked from the after folder's step."""
    lines = [f"- Layer: {layer}", "- Step: items", "- Items:", *(f"  - {json.dumps(x)}" for x in items)]
    return {"layer": layer, "phase": phase, "stage": None, "inputs": lines, "step": "items", "after": after}


def _with_answers(out, answers, items):
    """The outline out with each answer to a listed candidate item added to its stage's answers; others dropped."""
    listed = {(x["stage"], x["rule"]) for x in items}
    given = [a for a in answers if (a["stage"], a["candidate"]) in listed]
    return {**out, "stages": [_stage_answered(s, given) for s in out["stages"]]}


def _stage_answered(s, given):
    own = [{k: v for k, v in a.items() if k != "stage"} for a in given if a["stage"] == s["id"]]
    return {**s, "brief": {**s["brief"], "answers": [*s["brief"].get("answers", []), *own]}}


def _pair(ctx, a):
    """D4: the role of the layer of action args a at their up, pinned at build.json's row for it; a resume's pinned
    at its pick with up 0; a step-up try's one step up from the pick it leaves, or the top role's when that gives the
    pick again or the pick is premium (D2)."""
    layer, phase, held = a["layer"], a["phase"], a.get("resume") or a.get("step_up") or {}
    role, needs, left = LAYER_ROLES[layer], _needs(ctx, layer, phase), held.get("from")
    pin = held.get("pick") or left or ctx.settings.get(PINS.get(layer, ""))
    source = "step-up" if left else "build.json"
    if held.get("pick"):
        source = "session"
    steps = {"up": 0 if "resume" in a else a["up"], **({"pinned": pin, "pin_from": source} if pin else {})}
    tool = held.get("tool")
    pair = route(ctx, role, needs, steps, held=tool)
    if left and pair["tool"] == tool and (
        pair["name"] == left or route(ctx, role, needs, {"pinned": left}, held=tool)["premium"]
    ):
        role, pair = "top", route(ctx, "top", None, {}, held=tool)
    say(f"{' '.join(x for x in (layer, phase) if x)}: role {role}, up {steps['up']}, {pair['name']}: {pair['why']}")
    if "step_up" in a:
        label = feed_label("-".join(x for x in (layer, phase) if x), None, pair["model"], pair["effort"])
        print(f"{label} step-up: 3 tries failed on {left}, now {pair['name']}", file=sys.stderr, flush=True)
    return pair


def _needs(ctx, layer, phase):
    if layer == "plan":
        return PLAN_NEEDS
    if layer == "outline":
        return _outline_needs(ctx, _entry(ctx, phase))
    return {}


def _outline_needs(ctx, entry):
    """D5: an outline's needs from its phase entry's files and contracts."""
    files = {"files": entry.get("files", [])}
    held = len(modules(files))
    change = sum(MIDPOINTS.get(f.get("lines"), 0) for f in files["files"])
    return needs({"reasoning": 0, "modules": held, "span": held + len(entry.get("provides", [])),
                  "context_lines": context_lines(files, ctx.git, "HEAD"), "thinking": THINKING[band(change, *CHANGE_BANDS)]})


def _entry(ctx, phase):
    return next(ph for ph in read_json(ctx.plan_dir, "plan.json")["phases"] if ph["phase"] == phase)


def _inputs(ctx, a, after):
    """The call's input lines: its layer and phase, what changed since a resumed session's last step or else the
    plan folder and documents, and what it must address."""
    lines = [f"- Layer: {a['layer']}", *([f"- Phase: {a['phase']}"] if a["phase"] else []),
             *([f"- Step: {a['step']}"] if a.get("step") else []),
             *(changed_input(ctx.plan_dir, plan_docs(ctx), a) if after else _full(ctx, a))]
    for key, title in (("problems", "Problems"), ("verdicts", "Verdicts"), ("findings", "Findings")):
        lines += [f"- {title}:", *(f"  - {json.dumps(x)}" for x in a[key])] if a.get(key) else []
    return lines + answer_lines(ctx, a, after)


def _full(ctx, a):
    docs = [f"- {k.capitalize()}: `{v}`" for k, v in plan_docs(ctx).items() if v]
    return [f"- Plan folder: `{ctx.plan_dir}`", *_slice(ctx, a), *docs, *conventions_line(ctx.top),
            *_self_hosted(ctx, a["layer"]), *_quick(ctx, a["layer"])]


def _slice(ctx, a):
    """The plan slice line of an outline or outline-review call."""
    if a["layer"] not in ("outline", "outline-review"):
        return []
    return [slice_line(read_json(ctx.plan_dir, "plan.json"), a["phase"])]


def _self_hosted(ctx, layer):
    """The architecture call's `- Self-hosted:` line when a phase before the last edits a stored format's schema of the
    phased-delivery plugin the repository tracks: each later phase runs that plugin as of its start commit, so the
    changed plan-check reads the plan files the older plugin wrote. None otherwise."""
    if layer != "architecture":
        return []
    edits = []
    for ph in read_json(ctx.plan_dir, "plan.json")["phases"][:-1]:
        paths = [f["path"] for f in ph.get("files", [])]
        edits += [f"phase {ph['phase']} edits `{p}`" for p in paths if _plugin_schema(ctx.top, p)]
    return [f"- Self-hosted: {'; '.join(edits)}"] if edits else []


def _quick(ctx, layer):
    """The plan and outline calls' `- Size:` line on a quick run: the limits plan-check holds a quick plan to."""
    if ctx.args.size != "quick" or layer not in ("plan", "outline"):
        return []
    return [f"- Size: quick: at most {QUICK_PHASES} work phase before the docs phase, of at most {QUICK_STAGES} stages"]


def _plugin_schema(top, path):
    """Whether path is a stored format's schema of a phased-delivery plugin in the repository at top."""
    rel = next((s for s in STORED if path == s or path.endswith("/" + s)), None)
    if rel is None:
        return False
    try:
        manifest = load_json(os.path.join(top, path[:-len(rel)], ".claude-plugin", "plugin.json"))
    except ValueError:  # no manifest: a copied schema, not the plugin that builds the plan
        return False
    return isinstance(manifest, dict) and manifest.get("name") == "phased-delivery"


def _errors(checked):
    return [p for p in checked.problems if p["level"] == "error"]


def _write_plan(ctx, drafted, answers):
    """Write level 1's plan.json from the drafted plan with its stored and new readers, the reader answers and their
    affected files, and count the readers in planning.json; the readers."""
    stored = (read_json(ctx.plan_dir, "plan.json") or {}).get("readers", [])
    written = {**_sized(drafted, ctx.args.size), "readers": stored, "reader_answers": answers, "format": 3}
    readers = plan_readers(ctx.top, ctx.git.tracked(), written)
    affected = [a for a in answers if a["verdict"] == "affected"]
    plan = _with_readers(written, readers, affected)
    save_json(os.path.join(ctx.plan_dir, "plan.json"), plan)
    doc = read_planning(ctx.plan_dir)
    counts = {"total": len(readers), "affected": len({a["id"] for a in affected} & {r["id"] for r in readers})}
    _save_planning(ctx, {**doc, "readers": {**doc.get("readers", {}), "plan": counts}})
    return readers


def _sized(plan, size):
    """plan with the run's size as its verdict, plan-check's and assess's source; a change from the estimate's is
    noted in its evidence."""
    held = plan["size"]
    if held["verdict"] == size:
        return plan
    return {**plan, "size": {"verdict": size, "evidence": [*held["evidence"], f"planned with --size {size}"]}}


def _plan_errors(ctx, findings):
    """The errors of plan-check on the plan alone, and each path the plan findings need that no phase lists."""
    checked = _errors(gated("plan-check --plan-only", check_plan, ctx.plan_dir, ctx.top, plan_docs(ctx)))
    return checked + unlisted_problems(read_json(ctx.plan_dir, "plan.json"), findings, plan_rel(ctx))


def _with_readers(plan, readers, affected):
    """plan holding readers, each affected one's file added to its phase's files when missing (D8)."""
    listed = {r["id"]: r for r in readers}
    added = [listed[a["id"]] for a in affected if a["id"] in listed]
    return {**plan, "readers": readers, "phases": [_with_files(ph, added) for ph in plan["phases"]]}


def _with_files(ph, added):
    """Phase ph with the files of the added readers of its phase that its files lack, as edit, under 30."""
    held = {f["path"] for f in ph.get("files", [])}
    new = sorted({r["file"] for r in added if r["phase"] == ph["phase"]} - held)
    return {**ph, "files": [*ph.get("files", []), *({"path": p, **READER_FILE} for p in new)]} if new else ph


def _write_outline(ctx, phase, out):
    """Write phase's folder from level 2's output, a retry's stages replacing the last try's."""
    d = os.path.join(ctx.plan_dir, _entry(ctx, phase)["dir"])
    os.makedirs(d, exist_ok=True)
    for name in stage_names(d):
        os.remove(os.path.join(d, name))
    save_json(os.path.join(d, "phase.json"), {"brief": _noted(ctx, phase, out["phase"]), "record": {}})
    for s in out["stages"]:
        save_json(os.path.join(d, f"{s['id']}.json"), {"brief": s["brief"], "record": {}})
    _set_depends(ctx, phase)


def _outline_check(ctx, phase):
    """plan-check --outline-phase on phase's folder as written."""
    return gated("plan-check --outline-phase", check_outline_phase, ctx.plan_dir, ctx.top, plan_docs(ctx), phase)


def _set_depends(ctx, phase):
    """Once phase is outlined its depends_on follows from its stages' uses, so the script sets it."""
    plan = read_json(ctx.plan_dir, "plan.json")
    depends = derived_depends(plan, phase, phase_stages(ctx.plan_dir, plan))
    for ph in plan["phases"]:
        if ph["phase"] == phase:
            ph["depends_on"] = depends
    save_json(os.path.join(ctx.plan_dir, "plan.json"), plan)


def _final_check(ctx):
    """The full check of the plan; a clean one saves the planned picks."""
    checked = _drop_internal(ctx, _plan_check(ctx))
    problems = _errors(checked)
    if not problems:
        _save_planning(ctx, {**read_planning(ctx.plan_dir), "planned_picks": checked.picks})
    return {"problems": problems}


def _plan_check(ctx):
    return gated("plan-check", check, ctx.plan_dir, ctx.top, plan_docs(ctx), False, None)


def _drop_internal(ctx, checked):
    """D2: delete from plan.json each phase's provides entry an `internal` problem names that no other phase lists,
    record it under planning.json's dropped and check again; the check to route."""
    plan = read_json(ctx.plan_dir, "plan.json")
    named = dict.fromkeys(filter(None, map(_internal, _errors(checked))))
    drops = [(phase, name) for phase, name in named if _listers(plan, name) == [phase]]
    if not drops:
        return checked
    phases = [{**ph, "provides": [c for c in ph["provides"] if (ph["phase"], c["name"]) not in drops]}
              if "provides" in ph else ph for ph in plan["phases"]]
    save_json(os.path.join(ctx.plan_dir, "plan.json"), {**plan, "phases": phases})
    at, doc = utc(ctx.clock.now()), read_planning(ctx.plan_dir)
    added = [{"phase": phase, "name": name, "at": at} for phase, name in drops]
    _save_planning(ctx, {**doc, "dropped": [*doc.get("dropped", []), *added]})
    for phase, name in drops:
        say(f"dropped {name} from phase {phase}'s provides in plan.json: nothing uses it")
    return _plan_check(ctx)


def _internal(p):
    """The phase and contract name of an `internal` problem, from its providing stage's id and its msg; else None."""
    return (p["where"].split(".")[0], p["msg"].split(":")[0]) if p["kind"] == "internal" else None


def _listers(plan, name):
    """The phases whose plan.json provides list name."""
    return [ph["phase"] for ph in plan["phases"] if name in _provided_names(ph)]


def _provided_names(ph):
    return {c["name"] for c in ph.get("provides", [])}


def _renote(ctx, phase):
    """Rewrite phase's phase.json with its notes from the review runs, after its outline review."""
    path = os.path.join(ctx.plan_dir, _entry(ctx, phase)["dir"], "phase.json")
    doc = load_json(path)
    save_json(path, {**doc, "brief": _noted(ctx, phase, doc["brief"])})


def _noted(ctx, phase, brief):
    """D6: brief with the build findings for phase of each review's last accepted non-check run as its Review round
    1, at build notes, replacing those it held, so every write of phase.json keeps them."""
    reviews = {(r["layer"], r["phase"]): r for r in read_planning(ctx.plan_dir)["runs"]
               if r["layer"] in REVIEWS and r["result"] == "accepted" and r.get("step") != "check"}
    kept = [n for n in brief.get("notes", []) if not n.startswith(NOTE)]
    decisions = {d["id"]: d["text"] for d in read_json(ctx.plan_dir, "plan.json")["decisions"]}
    for run in reviews.values():
        kept += [_standalone(f"{NOTE}{f['stage'] or f['phase']}: {f['evidence']} {f['recommendation']}", decisions)
                 for f in run.get("findings") or [] if f["when"] == "build" and f.get("phase") == phase]
    return {**brief, "notes": kept}


def _standalone(note, decisions):
    """note with each plan.json decision id a reviewer cited replaced by the decision's text: a phase file stands
    alone, and plan-check refuses the ids in it."""
    return PLAN_IDS.sub(lambda m: f"the decision \"{decisions[m[0]]}\"" if m[0] in decisions else m[0], note)


def _save_planning(ctx, doc):
    save_json(os.path.join(ctx.plan_dir, "planning.json"), doc)


def _save_halt(ctx, halt):
    """Raise halt in planning.json, or with None clear it, closing the open entry of its halts history."""
    held = set_halt({"record": read_planning(ctx.plan_dir)}, halt, utc(ctx.clock.now()))["record"]
    _save_planning(ctx, held)


def _end(ctx, action):
    """Write the halt action's halt, and questions.json for a questions halt, then print the report: the exit."""
    a = action.args
    halt = {k: a[k] for k in ("step", "stage", "reason", "detail", "next", "layer", "phase")} \
        if action.kind == "halt" else None
    if halt:
        if "questions" in a:
            save_json(os.path.join(ctx.plan_dir, "questions.json"),
                  {"layer": a["layer"], "phase": a["phase"], "stage": None, "questions": a["questions"]})
        _save_halt(ctx, halt)
    print("\n".join(planning_report(ctx.plan_dir)))
    return HALTED if halt else PLANNED
