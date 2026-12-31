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
from pd.rules.plan import derived_depends, with_docs_phase
from pd.rules.plan_driver import PlanState, next_plan_action, unlisted_problems
from pd.rules.items import without_unused_files
from pd.rules.plan_entries import NOTE, last_run
from pd.rules.split import run_tool
from pd.rules.stage_checks import with_decision_texts
from pd.rules.tiers import PLAN_NEEDS
from pd.services.calls import reroute, route
from pd.services.inputs import conventions_line
from pd.services.load import context_lines
from pd.services.plan_check import check, check_outline_phase, check_plan
from pd.services.plan_revise import (amend_run, answer_lines, answered, call_args, check_reads, items_call,
                                     plan_docs, reviewed)
from pd.services.plan_sessions import (changed_input, phase_stages, plan_hashes, read_json, read_planning,
                                       resumable, staged_docs_phase, stamp_runs, with_docs_folder)
from pd.services.planner_call import LAYER_ROLES, planner_call, unless_final
from pd.services.readers import plan_readers, standing_answers
from pd.services.run_context import Halt, gated, plan_rel, say, utc
from pd.services.run_phase import configured, end_final, load_json, save_json, set_halt
from pd.services.spec_review import reviewed_spec

PLANNED, HALTED = 0, 10
KEPT_SECONDS = 3600  # a kept session older than this is removed when a run starts
PINS = {"plan": "plan_pair", "outline": "outline_pair", "architecture": "review_pair"}  # build.json's pins
REVIEWS = ("architecture", "outline-review")
CHANGE_BANDS = (500, 1500)  # an outline's thinking from its planned change lines
THINKING = (0, 1, 3)  # the need of each band: 1500 or more lines take a high-effort row
READER_FILE = {"action": "edit", "lines": "under 30"}  # how an affected reader joins its phase's files
STORED = [f"skills/{SCHEMAS[k]}" for k in ("plan", "phase", "stage")]  # the formats the plan folder's files are in


def run(ctx) -> int:
    """PLANNED or HALTED; the planning report is printed on stdout."""
    return configured(ctx, _loop, _keeper)


def _keeper(ctx, code):
    """At the start, code None, drop the kept sessions over an hour old and copy the rest into the config; at the end
    keep exactly the layers' last sessions after a halt or a quick exit 0, none after a full exit 0."""
    kept, now = os.path.join(ctx.plan_dir, "runs", "sessions"), ctx.clock.now()
    if code is None:
        sweep_kept(kept, now, KEPT_SECONDS)
        copy_in(kept, ctx.models.config)
        return
    remove_kept(kept)
    if code == HALTED or ctx.args.size == "quick":
        ran = [r for r in read_planning(ctx.plan_dir)["runs"] if r["result"] != "moved"]
        copy_out(ctx.models.config, kept, last_ids(ctx.plan_dir, ran))


def _loop(ctx):
    if (read_json(ctx.plan_dir, "planning.json") or {}).get("halt"):
        _save_halt(ctx, None)  # a rerun means the session has handled the halt
    held = read_json(ctx.plan_dir, "plan.json")
    plan = _sized(with_docs_folder(ctx.plan_dir, held), ctx.args.size) if held else None
    if plan != held:
        save_json(os.path.join(ctx.plan_dir, "plan.json"), plan)
    last = reviewed_spec(ctx)
    while True:
        action = next_plan_action(_state(ctx, last))
        if action.kind == "halt" or action.args.get("step") == "report":
            return _end(ctx, action)
        last = {"kind": action.kind, **action.args, **_carry(ctx, action)}


def _state(ctx, last):
    if last and last.get("halt"):  # decided from last alone: after a final halt a record may be unreadable
        return PlanState(None, {}, {}, last, ctx.args.size, ctx.settings, ctx.clock.now(), {})
    plan = read_json(ctx.plan_dir, "plan.json")
    docs = staged_docs_phase(ctx.plan_dir, plan or {})
    return PlanState(plan, phase_stages(ctx.plan_dir, plan), read_planning(ctx.plan_dir), last, ctx.args.size,
                     ctx.settings, ctx.clock.now(), plan_hashes(ctx.plan_dir, plan_docs(ctx)), docs and docs["phase"])


def _carry(ctx, action):
    """A Halt raised in the action is returned as {halt}."""
    try:
        return _final_check(ctx) if action.kind == "finish" else _call(ctx, action)
    except Halt as h:
        return {"halt": {"reason": h.reason, "detail": h.detail}}


def _call(ctx, action):
    """The runs are stamped after the last write, so the stamp holds the plan folder as the call left it."""
    a, held = call_args(ctx, action.args), len(read_planning(ctx.plan_dir)["runs"])
    pair = _pair(ctx, a)
    with unless_final(ctx, lambda: stamp_runs(ctx.plan_dir, plan_docs(ctx), held, a.get("step_up"))):
        while True:
            found = _step(ctx, a, pair)
            if "restart" not in found and found.get("result") != "moved":
                return {"pair": pair, **found}
            again = found.get("restart") or reroute(ctx, found["label"], found.get("pair", pair), found["refusal"])
            pair, a = again, {**a, "restart_draft": True}


def _step(ctx, a, pair):
    layer, phase = a["layer"], a["phase"]
    check_reads(ctx, a, pair["tool"])
    other_tool = a.get("restart_draft") or ("resume" in a and run_tool(a["resume"]) != pair["tool"])
    after = None if other_tool else resumable(ctx.plan_dir, ctx.models.config, a)
    step = a.get("step") or ("retry" if a.get("retry") else "draft")
    resumed = {"after": after, "resume": True} if after else {}
    ask = {"layer": layer, "phase": phase, "stage": None, "inputs": _inputs(ctx, a, after), "step": step, **resumed}
    res = planner_call(ctx, ask, pair)
    a = {**a, "other_tool": other_tool}
    found, out = _found(res), res["output"]
    if res["result"] == "files":
        return _requested(ctx, phase, res)
    if res["result"] != "accepted":
        return answered(ctx, a, after, res, found)
    if layer in REVIEWS:
        stored = reviewed(ctx, a, out)
        if layer == "outline-review":
            _renote(ctx, phase)
        return {**found, **stored}
    finish = _plan_steps if layer == "plan" else _outline_steps
    outcome = finish(ctx, {**a, "pair": pair}, res)
    if "restart" in outcome:
        return outcome
    return answered(ctx, a, after, res, outcome)


def _requested(ctx, phase, res):
    """The driver lists the paths of an outline's files request in plan.json itself. A plan that then fails its own
    check is put back, and the requests are findings for a plan revise to list."""
    asked = res["output"]["files_request"]
    findings = [{"type": "files-request", "when": "plan", "phase": phase, "stage": None, "files": [x["path"]],
                 "evidence": x["why"], "recommendation": f"List {x['path']} in the files of phase {phase}."}
                for x in asked]
    listed = _list_files(ctx, phase, asked)
    amend_run(ctx.plan_dir, {"findings": findings, "listed": listed})
    return {**_found(res), "findings": findings, "listed": listed}


def _list_files(ctx, phase, asked):
    """True when the plan passes its check with them; else plan.json is as it was."""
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
    """session is the call's own, which a retry resumes."""
    asked = {"questions": res["output"]["questions"]} if res["result"] == "questions" else {}
    asked |= {k: res[k] for k in ("label", "refusal") if k in res}
    return {"result": res["result"], "outside": res["outside"], "denied": res["denied"],
            "folder": res["folder"], "session": res["own_session"], **asked}


def _judged(ctx, found, problems):
    """Also recorded on planning.json's last run."""
    outcome = "failed" if problems else "accepted"
    amend_run(ctx.plan_dir, {"gate": problems, "result": outcome})
    return {**found, "result": outcome, "problems": problems}


def _plan_steps(ctx, call, res):
    findings, out = call.get("findings") or [], res["output"]
    answers = out.get("reader_answers", [])
    asked = _write_plan(ctx, out["plan"], answers)
    if not asked:
        return _judged(ctx, _found(res), _plan_errors(ctx, findings))
    items, pair = items_call(ctx, call, asked, res["folder"])
    if items is None:
        return {"restart": pair}
    found = {**_found(items), "pair": pair}
    if items["result"] != "accepted":
        return found
    given = items["output"]
    _write_plan(ctx, given.get("plan", out["plan"]), [*answers, *given["reader_answers"]])
    return _judged(ctx, found, _plan_errors(ctx, findings))


def _outline_steps(ctx, call, res):
    phase, out = call["phase"], res["output"]
    _write_outline(ctx, phase, out)
    listed = _outline_check(ctx, phase)
    if not listed.items:
        return _judged(ctx, _found(res), _errors(listed))
    items, pair = items_call(ctx, call, listed.items, res["folder"])
    if items is None:
        return {"restart": pair}
    found = {**_found(items), "pair": pair}
    if items["result"] != "accepted":
        return found
    given = items["output"]
    _write_outline(ctx, phase, _with_answers({**out, **given}, given["answers"], listed.items))
    return _judged(ctx, found, _errors(_outline_check(ctx, phase)))


def _with_answers(out, answers, items):
    """An answer to no listed item is dropped."""
    listed = {(x["stage"], x["rule"]) for x in items}
    given = [a for a in answers if (a["stage"], a["candidate"]) in listed]
    return {**out, "stages": [_stage_answered(s, given) for s in out["stages"]]}


def _stage_answered(s, given):
    own = [{k: v for k, v in a.items() if k != "stage"} for a in given if a["stage"] == s["id"]]
    return {**s, "brief": {**s["brief"], "answers": [*s["brief"].get("answers", []), *own]}}


def _pair(ctx, a):
    """A resume stays on its session's pick. A step-up try goes one step up from the pick it leaves, or to the top role
    when that gives the pick again or the pick is premium. Any other call takes build.json's pin for its layer, if
    any."""
    layer, phase, held = a["layer"], a["phase"], a.get("resume") or a.get("step_up") or {}
    role, needs, work = LAYER_ROLES[layer], _needs(ctx, layer, phase), ":".join(x for x in (layer, phase) if x)
    left, tool = held.get("from"), held.get("tool")
    pin = held.get("pick") or left or ctx.settings.get(PINS.get(layer, ""))
    source = "step-up" if left else "build.json"
    if held.get("pick"):
        source = "session"
    steps = {"work": work, "up": 0 if "resume" in a else a["up"], **({"pinned": pin, "pin_from": source} if pin else {})}
    pair = route(ctx, role, needs, steps, held=tool)
    if left and pair["tool"] == tool and (
        pair["name"] == left or route(ctx, role, needs, {"work": work, "pinned": left}, held=tool)["premium"]
    ):
        role, pair = "top", route(ctx, "top", None, {"work": work}, held=tool)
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
    files = {"files": entry.get("files", [])}
    held = len(modules(files))
    change = sum(MIDPOINTS.get(f.get("lines"), 0) for f in files["files"])
    return needs({"reasoning": 0, "modules": held, "span": held + len(entry.get("provides", [])),
                  "context_lines": context_lines(files, ctx.git, "HEAD"), "thinking": THINKING[band(change, *CHANGE_BANDS)]})


def _entry(ctx, phase):
    return next(ph for ph in read_json(ctx.plan_dir, "plan.json")["phases"] if ph["phase"] == phase)


def _inputs(ctx, a, after):
    """A call that resumes the after folder's session is told what changed since its last step, not the whole plan
    folder."""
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
    if a["layer"] not in ("outline", "outline-review"):
        return []
    return [slice_line(read_json(ctx.plan_dir, "plan.json"), a["phase"])]


def _self_hosted(ctx, layer):
    """Each later phase runs the plugin as of its start commit, so when a phase before the last edits a stored format's
    schema of the phased-delivery plugin in the repository, the changed plan-check reads the plan files the older plugin
    wrote."""
    if layer != "architecture":
        return []
    edits = []
    for ph in read_json(ctx.plan_dir, "plan.json")["phases"][:-1]:
        paths = [f["path"] for f in ph.get("files", [])]
        edits += [f"phase {ph['phase']} edits `{p}`" for p in paths if _plugin_schema(ctx.top, p)]
    return [f"- Self-hosted: {'; '.join(edits)}"] if edits else []


def _quick(ctx, layer):
    if ctx.args.size != "quick" or layer not in ("plan", "outline"):
        return []
    return [f"- Size: quick: at most {QUICK_PHASES} work phase, of at most {QUICK_STAGES} stages"]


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


def _write_plan(ctx, drafted, given):
    """The readers without an answer."""
    held = read_json(ctx.plan_dir, "plan.json") or {}
    readers = plan_readers(ctx.top, ctx.git.tracked(), {**drafted, "readers": held.get("readers", [])})
    answers = standing_answers(held, readers, without_unused_files(given))
    written = {**_sized(drafted, ctx.args.size), "reader_answers": answers, "format": 3}
    affected = [a for a in answers if a["verdict"] == "affected"]
    plan = with_docs_phase(_with_readers(written, readers, affected), staged_docs_phase(ctx.plan_dir, held))
    save_json(os.path.join(ctx.plan_dir, "plan.json"), with_docs_folder(ctx.plan_dir, plan))
    doc = read_planning(ctx.plan_dir)
    counts = {"total": len(readers), "affected": len({a["id"] for a in affected} & {r["id"] for r in readers})}
    _save_planning(ctx, {**doc, "readers": {**doc.get("readers", {}), "plan": counts}})
    answered = {a["id"] for a in answers}
    return [r for r in readers if r["id"] not in answered]


def _sized(plan, size):
    """The verdict is what plan-check and assess read; a change from the estimate's is noted in its evidence."""
    held = plan["size"]
    if held["verdict"] == size:
        return plan
    return {**plan, "size": {"verdict": size, "evidence": [*held["evidence"], f"planned with --size {size}"]}}


def _plan_errors(ctx, findings):
    """Includes each path the plan findings need that no phase lists."""
    checked = _errors(gated("plan-check --plan-only", check_plan, ctx.plan_dir, ctx.top, plan_docs(ctx)))
    return checked + unlisted_problems(read_json(ctx.plan_dir, "plan.json"), findings, plan_rel(ctx))


def _with_readers(plan, readers, affected):
    listed = {r["id"]: r for r in readers}
    added = [listed[a["id"]] for a in affected if a["id"] in listed]
    return {**plan, "readers": readers, "phases": [_with_files(ph, added) for ph in plan["phases"]]}


def _with_files(ph, added):
    held = {f["path"] for f in ph.get("files", [])}
    new = sorted({r["file"] for r in added if r["phase"] == ph["phase"]} - held)
    return {**ph, "files": [*ph.get("files", []), *({"path": p, **READER_FILE} for p in new)]} if new else ph


def _write_outline(ctx, phase, out):
    """The last try's stages are deleted."""
    out = with_decision_texts(out, _foreign_decisions(ctx, phase))
    d = os.path.join(ctx.plan_dir, _entry(ctx, phase)["dir"])
    os.makedirs(d, exist_ok=True)
    for name in stage_names(d):
        os.remove(os.path.join(d, name))
    save_json(os.path.join(d, "phase.json"), {"brief": _noted(ctx, phase, out["phase"]), "record": {}})
    for s in out["stages"]:
        save_json(os.path.join(d, f"{s['id']}.json"), {"brief": s["brief"], "record": {}})
    _set_depends(ctx, phase)


def _foreign_decisions(ctx, phase):
    """The texts by id of the decisions phase's file does not define."""
    return {d["id"]: d["text"] for d in read_json(ctx.plan_dir, "plan.json")["decisions"]
            if not {"all", phase} & set(d["phases"])}


def _outline_check(ctx, phase):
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
    """A clean check saves the planned picks."""
    checked = _drop_internal(ctx, _plan_check(ctx))
    problems = _errors(checked)
    if not problems:
        _save_planning(ctx, {**read_planning(ctx.plan_dir), "planned_picks": checked.picks})
    return {"problems": problems}


def _plan_check(ctx):
    return gated("plan-check", check, ctx.plan_dir, ctx.top, plan_docs(ctx), False, None)


def _drop_internal(ctx, checked):
    """Delete from plan.json each provides entry an `internal` problem names that no other phase lists, record it under
    planning.json's dropped and check again; returns the check that stands."""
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
    """The (phase, contract name) of an `internal` problem, from its providing stage's id and its msg; else None."""
    return (p["where"].split(".")[0], p["msg"].split(":")[0]) if p["kind"] == "internal" else None


def _listers(plan, name):
    return [ph["phase"] for ph in plan["phases"] if name in _provided_names(ph)]


def _provided_names(ph):
    return {c["name"] for c in ph.get("provides", [])}


def _renote(ctx, phase):
    path = os.path.join(ctx.plan_dir, _entry(ctx, phase)["dir"], "phase.json")
    doc = load_json(path)
    save_json(path, {**doc, "brief": _noted(ctx, phase, doc["brief"])})


def _noted(ctx, phase, brief):
    """brief with the build findings for phase of each review's last accepted non-check run as build notes, replacing
    those it held, so every write of phase.json keeps them."""
    runs = read_planning(ctx.plan_dir)["runs"]
    reviewed = dict.fromkeys((r["layer"], r["phase"]) for r in runs if r["layer"] in REVIEWS)
    last = [at for layer, of in reviewed if (at := last_run(runs, layer, of, True)) >= 0]
    kept = [n for n in brief.get("notes", []) if not n.startswith(NOTE)]
    decisions = {d["id"]: d["text"] for d in read_json(ctx.plan_dir, "plan.json")["decisions"]}
    for at in last:
        found = [f"{NOTE}{f['stage'] or f['phase']}: {f['evidence']} {f['recommendation']}"
                 for f in runs[at].get("findings") or [] if f["when"] == "build" and f.get("phase") == phase]
        kept += with_decision_texts(found, decisions, prose=True)
    return {**brief, "notes": kept}


def _save_planning(ctx, doc):
    save_json(os.path.join(ctx.plan_dir, "planning.json"), doc)


def _save_halt(ctx, halt):
    """halt None clears it, closing the open entry of the halts history."""
    _save_planning(ctx, set_halt({"record": read_planning(ctx.plan_dir)}, halt, utc(ctx.clock.now()))["record"])


def _end(ctx, action):
    a = action.args
    halt = {k: a[k] for k in ("step", "stage", "reason", "detail", "next", "layer", "phase")} \
        if action.kind == "halt" else None
    if ctx.final:
        return end_final(halt, lambda: _save_halt(ctx, halt), lambda: planning_report(ctx.plan_dir))
    if halt:
        if "questions" in a:
            save_json(os.path.join(ctx.plan_dir, "questions.json"),
                  {"layer": a["layer"], "phase": a["phase"], "stage": None, "questions": a["questions"]})
        _save_halt(ctx, halt)
    print("\n".join(planning_report(ctx.plan_dir)))
    return HALTED if halt else PLANNED
