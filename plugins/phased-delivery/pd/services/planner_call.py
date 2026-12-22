"""One planning call: a claude -p call with its layer's guide as its system prompt and the layer's JSON schema,
on read-only tools, its repository changes outside the plan folder undone."""

import os

from pd.data.plan import ANSWERS, OPTIONAL, layer_schema
from pd.effects.commands import write
from pd.rules.driver import call_verdict
from pd.rules.gate import scope
from pd.rules.split import choice_line
from pd.render.feed import feed_label
from pd.services.calls import call_folder, call_limits, following, refused
from pd.services.run_context import Halt, plan_rel, restore, say, utc
from pd.services.run_phase import load_json, save_json

# D7: planning only, by its tools: the call reads the repository and the driver writes the plan JSON
PLANNING_TOOLS = ("Read", "Grep", "Glob")
LAYER_ROLES = {"plan": "plan", "outline": "outline", "brief": "brief", "architecture": "review",
               "outline-review": "pass"}
# the call folder's file naming its exchange's session id, the draft's, which every later step's run records
EXCHANGE = "exchange"
EMPTY_PLANNING = {"runs": [], "halt": None, "halts": [], "planned_picks": {}}


def planner_call(ctx, ask: dict, pair: dict) -> dict:
    """Run ask's planning call ({layer, phase, stage, inputs, step, after}) at pair; {exit, result, output, tokens,
    cache_read, cost, seconds, outside, denied, session_id, own_session, folder}. Reads only ctx.plan_dir, top, work,
    git, models, clock and routing.

    A draft (step draft or none), or a retry with no after folder, starts a new session; an items step, or a retry
    with an after folder, forks the session of that folder with the same pair, schema, tools and guide. A retry
    whose ask has `kept` true may answer with the answers part alone, its caller keeping the draft. session_id
    is the exchange's: its draft's, or a new session's own; own_session is the step's own, None when it ended with
    none, which a retry must not resume.

    Every change the call leaves in the repository or the plan folder is undone and rejects it, as does each denied
    path a codex call reached; outside holds both, denied the latter. A first stall reruns; a second is a
    refusal while the other tool is not out, else it raises Halt stalled. Each try is appended to planning.json, its gate and findings None for the driver's gate to fill.

    A call its tool refused is not rerun: its folder is kept as <folder>.rejected-1, its changes undone without
    rejecting it, and its result `moved` comes with label (the call's label) and refusal (tool_refusal's answer).

    An ask's `resume` true beside after continues that folder's session instead of forking it."""
    step = ask.get("step") or "draft"
    after = ask.get("after")
    continued = "resume" if ask.get("resume") else "fork"
    begun = {"mode": "new"} if after is None else {"mode": continued, "after": after}
    # each later step its own run folder after the draft's label (D2)
    label = "-".join(str(x) for x in (ask["layer"], ask.get("stage") or ask.get("phase"), step != "draft" and step)
                     if x)
    folder = call_folder(ctx.work, label)
    job = {"ask": ask, "step": step, "label": label, "folder": folder,
           "exchange": None if after is None else _exchange(after),
           "pair": {**pair, "json_schema": layer_schema(ask["layer"]), "tools": PLANNING_TOOLS,
                    "deny_reads": _denied(ctx), **_denied_files(ctx), "session": begun}}
    say(choice_line(label, pair["split"], pair.get("preference")))
    result, tried = _tries(ctx, job)
    outside = sorted([*tried["outside"], *result.denied])
    kept, refusal = tried["folder"], tried["refusal"]
    if refusal:
        verdict = "moved"
    else:
        verdict = "rejected" if outside else _verdict(result, ask["layer"], step, bool(ask.get("kept")))
    session = _record(ctx, {**job, "folder": kept}, result, {**tried, "outside": outside, "result": verdict})
    if session and not refusal:
        write(os.path.join(kept, EXCHANGE), session)
    moved = {"label": label, "refusal": refusal} if refusal else {}
    return {"exit": result.exit, "result": verdict, "output": result.structured, "tokens": result.tokens,
            "cache_read": result.cache_read, "cost": result.cost, "seconds": tried["seconds"],
            "outside": outside, "denied": result.denied, "session_id": session, "own_session": result.session_id,
            "folder": kept, **moved}


def _exchange(after):
    """The exchange's session id that the after folder's step recorded; None when it holds none."""
    path = os.path.join(after, EXCHANGE)
    if not os.path.exists(path):
        return None
    with open(path) as f:
        return f.read().strip() or None


def _denied(ctx):
    """The folders a planning call may not read: this run's call folders, in the work folder, which a --work option
    may put outside runs/, every run's under the plan folder's runs/, then the kept layer sessions. The run's
    claude-config, where Claude Code saves oversized tool results for the call to read, stays readable."""
    runs = os.path.join(ctx.plan_dir, "runs")
    return list(dict.fromkeys([*_forms([(ctx.work, "[0-9]*"), (runs, "*/*/[0-9]*")]), *_forms([(runs, "sessions")])]))


def _denied_files(ctx):
    """The pair's deny_files: the transcripts in the run's config folder, none when no config is set; the
    <session id>/ folders beside them, which hold the call's own saved tool results, stay readable."""
    config = ctx.models.config
    return {"deny_files": _forms([(config, os.path.join("projects", "*", "*.jsonl"))])} if config else {}


def _forms(folders):
    """Each (folder, glob) joined, from the folder's absolute path and then from its realpath, deduplicated."""
    named = [os.path.join(os.path.abspath(folder), glob) for folder, glob in folders]
    real = [os.path.join(os.path.realpath(folder), glob) for folder, glob in folders]
    return list(dict.fromkeys([*named, *real]))


def _tries(ctx, job):
    """(result, {started, seconds, outside, folder, refusal}) of the call's last try, after its reruns; each try's
    changes undone."""
    folder = job["folder"]
    stalls = 0
    while True:
        before = set(ctx.git.changed_paths()), _plan_files(ctx.plan_dir)
        os.makedirs(folder)
        result, timed = _one(ctx, job)
        outside = _undo(ctx, before)
        refusal = refused(ctx, job["pair"]["tool"], result.exit, folder, stalls)
        verdict = call_verdict(result.exit, stalls, result.exit == 10, refusal)
        if verdict == "done":
            return result, {**timed, "outside": outside, "folder": folder, "refusal": None}
        if verdict == "moved":
            os.rename(folder, f"{folder}.rejected-1")  # no later try takes this call's name
            return result, {**timed, "outside": outside, "folder": f"{folder}.rejected-1", "refusal": refusal}
        _record(ctx, job, result, {**timed, "result": "stalled", "outside": outside})
        if verdict != "rerun":
            twice = " twice" if stalls else ""
            raise Halt("stalled", f"the {job['label']} call stalled{twice}; see {folder}/stall.md")
        stalls += 1
        os.rename(folder, f"{folder}.stalled-{stalls}")  # kept beside the rerun's folder


def _one(ctx, job):
    """One try of the call, its progress.log (thinking, tool calls) followed into the feed: (CallResult,
    {started, seconds})."""
    pair, folder = job["pair"], job["folder"]
    say(f"{job['label']}: {pair['model']} {pair['effort']}, cap ${pair['cap_usd']}; progress: {folder}/progress.log")
    started, begun = utc(ctx.clock.now()), ctx.clock.monotonic()
    with following(feed_label(job["label"], None, pair["model"], pair["effort"]), folder):
        result = ctx.models.call(job["ask"]["layer"], job["ask"]["inputs"], None, job["pair"], folder, call_limits())
    return result, {"started": started, "seconds": round(ctx.clock.monotonic() - begun)}


def _undo(ctx, before):
    """Restore the repository paths clean before the try and put the plan folder's files back; the paths changed,
    relative to the repository, sorted."""
    clean_before, plan_before = before
    changed = [p for p in ctx.git.changed_paths() if p not in clean_before]
    outside = scope(changed, {"files": []}, False, False, plan_rel(ctx))[0]
    restore(ctx, outside)
    plan_now = _plan_files(ctx.plan_dir)
    for path in plan_now.keys() - plan_before.keys():
        os.remove(path)
    put_back = [p for p, data in plan_before.items() if plan_now.get(p) != data]
    for path in put_back:
        with open(path, "wb") as f:
            f.write(plan_before[path])
    undone = [*(plan_now.keys() - plan_before.keys()), *put_back]
    return sorted(outside + [os.path.relpath(p, ctx.top) for p in undone])


def _plan_files(plan_dir):
    """{path: bytes} of every file under the plan folder but the driver's logs under runs/."""
    runs = os.path.join(plan_dir, "runs")
    paths = []
    for d, _, names in os.walk(plan_dir):
        if not (d + "/").startswith(runs + "/"):
            paths += [os.path.join(d, n) for n in names]
    return {p: _bytes(p) for p in paths}


def _bytes(path):
    with open(path, "rb") as f:
        return f.read()


def _verdict(result, layer, step, kept=False):
    """error, questions, files or accepted: files for an outline's files_request; an accepted output holds every
    field of the part its step must fill, the answers part for an items step, the draft part for any other (D1);
    with kept, the answers part alone is accepted too; a check step holds findings and verdicts."""
    out = result.structured
    if result.exit != 0 or not isinstance(out, dict):
        return "error"
    if "questions" in out:
        return "questions"
    if "files_request" in out:
        return "files"
    if step == "check":
        return "accepted" if {"findings", OPTIONAL["review"]} <= set(out) else "error"
    answers = {ANSWERS.get(layer)}
    fields = set(layer_schema(layer)["properties"]) - {"questions", "files_request", *OPTIONAL.values()}
    draft = [fields - answers, fields & answers] if kept else [fields - answers]
    parts = [fields & answers] if step == "items" else draft
    return "accepted" if any(part <= set(out) for part in parts) else "error"


def _record(ctx, job, result, outcome):
    """Append the try to planning.json and charge a premium pair's cost to the plan folder's Fable share, nothing
    for a moved try of unknown cost; the exchange's session id, which the run records."""
    ask, pair = job["ask"], job["pair"]
    session = result.session_id if pair["session"]["mode"] == "new" else job["exchange"]
    run = {"layer": ask["layer"], "phase": ask.get("phase"), "stage": ask.get("stage"),
           "role": LAYER_ROLES[ask["layer"]], "model": pair["model"], "effort": pair["effort"],
           "tokens": result.tokens, "cache_read": result.cache_read, "cost": result.cost,
           "seconds": outcome["seconds"], "started": outcome["started"], "result": outcome["result"], "gate": None,
           "findings": None, "outside": outcome["outside"], "step": job["step"], "session": session,
           "folder": os.path.relpath(job["folder"], ctx.plan_dir), "ended": utc(ctx.clock.now()),
           "pick": pair["name"], "cache": result.cache, "cache_write": result.cache_write,
           "mode": pair["session"]["mode"], "seen": {}, "tool": pair["tool"], "split": pair["split"]}
    path = os.path.join(ctx.plan_dir, "planning.json")
    doc = load_json(path) if os.path.exists(path) else EMPTY_PLANNING
    save_json(path, {**doc, "runs": [*doc["runs"], run]})
    cost = result.cost if isinstance(result.cost, (int, float)) else None
    if cost is not None or outcome["result"] != "moved":
        ctx.routing.charge(pair, cost, ask.get("stage") or ask.get("phase") or ask["layer"])
    return session
