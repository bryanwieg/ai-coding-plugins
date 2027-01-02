import contextlib
import os
import sys
from functools import partial

from pd.data.files import load_json, save_json, validate
from pd.data.plan import ANSWERS, OPTIONAL, call_schema, layer_schema, without_owned
from pd.effects import codex
from pd.effects.baseline import Baseline
from pd.effects.commands import write
from pd.effects.models import CallResult
from pd.effects.usage import tool_refusal
from pd.rules.driver import call_verdict
from pd.rules.split import choice_line
from pd.render.feed import feed_label
from pd.services.calls import call_folder, call_limits, following, refused, reroute
from pd.services.run_context import Halt, guarded, say, utc

# no tool that writes: only the driver writes the plan JSON
PLANNING_TOOLS = ("Read", "Grep", "Glob")
LAYER_ROLES = {"plan": "plan", "outline": "outline", "brief": "brief", "architecture": "review",
               "outline-review": "pass", "spec-review": "review",
               "brief-review": "pass"}
# the call folder's file naming its exchange's session id, the draft's, which every later step's run records
EXCHANGE = "exchange"
EMPTY_PLANNING = {"runs": [], "halt": None, "halts": [], "planned_picks": {}}


def planner_call(ctx, ask: dict, pair: dict) -> dict:
    """Run ask's planning call ({layer, phase, stage, inputs, step, after, kept, resume}) at pair.

    A call with no after folder starts a new session; one with it continues that folder's session when resume is true
    or the tool is codex (a forked Codex thread misses the prompt cache), and forks it otherwise, with the same pair,
    schema, tools and guide. A retry with `kept` true may answer with the answers
    part alone, its caller keeping the draft. session_id is the exchange's: its draft's, or a new session's own;
    own_session is the step's own, None when it ended with none, which a retry must not resume.

    Every change the call leaves in the repository or the plan folder is undone and rejects it, as does each denied
    path a codex call reached; outside holds both, denied the latter. A first stall reruns; a second is a
    refusal while the other tool is not out, else it raises Halt stalled. Each try is appended to planning.json, its
    gate and findings None for the driver's gate to fill. A try whose baseline cannot be taken or put back raises a
    final Halt build-error and appends no run.

    A call its tool refused is not rerun: its folder is kept as <folder>.rejected-1, its changes undone without
    rejecting it, and its result `moved` comes with label (the call's label) and refusal (tool_refusal's answer)."""
    step = ask.get("step") or "draft"
    after = ask.get("after")
    continued = "resume" if ask.get("resume") or pair["tool"] == "codex" else "fork"
    begun = {"mode": "new"} if after is None else {"mode": continued, "after": after}
    label = "-".join(str(x) for x in (ask["layer"], ask.get("stage") or ask.get("phase"), step != "draft" and step)
                     if x)
    folder = call_folder(ctx.work, label)
    job = {"ask": ask, "step": step, "label": label, "folder": folder,
           "exchange": None if after is None else _exchange(after),
           "pair": {**pair, "json_schema": layer_schema(ask["layer"]), "tools": PLANNING_TOOLS,
                    **_deny_rules(ctx), "session": begun,
                    **({"read_whole": _read_whole(ctx)} if ask["layer"] == "plan" else {})}}
    say(choice_line(label, pair["split"], pair.get("preference")))
    result, tried = _tries(ctx, job)
    outside = [*tried["outside"], *result.denied]
    kept, refusal = tried["folder"], tried["refusal"]
    if refusal:
        verdict = "moved"
    else:
        verdict = "rejected" if outside else _verdict(result, ask["layer"], step, bool(ask.get("kept")))
    session = _record(ctx, {**job, "folder": kept}, result, {**tried, "outside": outside, "result": verdict})
    if session and not refusal:
        write(os.path.join(kept, EXCHANGE), session)
    moved = {"label": label, "refusal": refusal} if refusal else {}
    output = without_owned(ask["layer"], result.structured) if isinstance(result.structured, dict) else None
    return {"exit": result.exit, "result": verdict, "output": output, "tokens": result.tokens,
            "cache_read": result.cache_read, "cost": result.cost, "seconds": tried["seconds"],
            "outside": outside, "denied": result.denied, "session_id": session, "own_session": result.session_id,
            "folder": kept, **moved}


def _read_whole(ctx):
    """The documents a plan call reads in full, as absolute paths."""
    args = getattr(ctx, "args", None)
    named = [getattr(args, "spec", None), getattr(args, "design", None), os.path.join(ctx.top, "CONVENTIONS.md"),
             os.path.join(ctx.plan_dir, "plan.json")]
    return [os.path.abspath(path) for path in named if path]


def _exchange(after):
    """The exchange's session id that the after folder's step recorded; None when it holds none."""
    path = os.path.join(after, EXCHANGE)
    if not os.path.exists(path):
        return None
    with open(path) as f:
        return f.read().strip() or None


def denied_reads(ctx, tool: str) -> tuple[list[str], list[str]]:
    """(folder globs, file globs) that a planning call of tool may not read."""
    rules = _deny_rules(ctx)
    if tool == "codex":
        return codex.barred(rules)
    return rules["deny_reads"], rules.get("deny_files", [])


def _deny_rules(ctx):
    """deny_reads covers this run's call folders by the work folder too, which a --work option may put outside runs/.
    The run's claude-config stays readable but for its transcripts, deny_files: Claude Code saves oversized tool results
    there for the call to read."""
    runs = os.path.join(ctx.plan_dir, "runs")
    folders = [*_forms([(ctx.work, "[0-9]*"), (runs, "*/*/[0-9]*")]), *_forms([(runs, "sessions")])]
    config = ctx.models.config
    files = {"deny_files": _forms([(config, os.path.join("projects", "*", "*.jsonl"))])} if config else {}
    return {"deny_reads": list(dict.fromkeys(folders)), **files}


def _forms(folders):
    """By the folder's absolute path and by its realpath, as a call may spell either."""
    named = [os.path.join(os.path.abspath(folder), glob) for folder, glob in folders]
    real = [os.path.join(os.path.realpath(folder), glob) for folder, glob in folders]
    return list(dict.fromkeys([*named, *real]))


def _tries(ctx, job):
    """(result, {started, seconds, outside, folder, refusal}) of the last try; each try's changes are undone."""
    folder = job["folder"]
    stalls = 0
    while True:
        os.makedirs(folder)
        (result, timed), outside = undone(ctx, lambda: _one(ctx, job))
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
        os.rename(folder, f"{folder}.stalled-{stalls}")


def _one(ctx, job):
    """(CallResult, {started, seconds}) of one try."""
    pair, folder = job["pair"], job["folder"]
    say(f"{job['label']}: {pair['model']} {pair['effort']}, cap ${pair['cap_usd']}; progress: {folder}/progress.log")
    started, begun = utc(ctx.clock.now()), ctx.clock.monotonic()
    with following(feed_label(job["label"], None, pair["model"], pair["effort"]), folder):
        result = ctx.models.call(job["ask"]["layer"], job["ask"]["inputs"], None, job["pair"], folder, call_limits())
    return result, {"started": started, "seconds": round(ctx.clock.monotonic() - begun)}


def undone(ctx, run) -> tuple:
    """(run()'s result, the paths it changed), each change in ctx's repository and plan folder put back.
    A baseline that cannot be taken, compared or put back raises a final Halt build-error."""
    baseline = guarded(Baseline, ctx.git, ctx.plan_dir, [ctx.work])
    try:
        result = run()
    finally:
        changed = guarded(baseline.changed)
        guarded(baseline.restore)
        baseline.close()
    return result, changed


def routed_report(ctx, kind: str, label: str, inputs: list[str], pair: dict) -> tuple[CallResult, list[str]]:
    """Report only the last attempt's changed paths. All attempts' edits are restored."""
    phase = getattr(ctx, "feed_phase", None)
    while True:
        folder = call_folder(ctx.work, kind)
        os.makedirs(folder)
        progress = (_follow_report(ctx.models, feed_label(kind, phase, pair["model"], pair["effort"]), folder)
                    if phase is not None else contextlib.nullcontext())
        with progress:
            result, changed = undone(ctx, partial(ctx.models.call, kind, inputs, None, pair, folder, call_limits()))
        refusal = tool_refusal(pair["tool"], result.exit, folder)
        if refusal is None:
            return result, changed
        pair = reroute(ctx, label, pair, refusal)


@contextlib.contextmanager
def _follow_report(models, label, folder):
    original = models.say
    models.say = lambda text: print("\n".join(f"{label} {line}" for line in text.split("\n")),
                                    file=sys.stderr, flush=True)
    try:
        with following(label, folder):
            yield
    finally:
        models.say = original


def report_problem(result: CallResult, kind: str) -> str | None:
    if result.exit:
        return f"exit {result.exit}"
    problems = validate(result.structured, call_schema(kind))
    if not problems:
        return None
    where, problem = problems[0]
    return f"no valid structured report: {where + ': ' if where else ''}{problem}"


@contextlib.contextmanager
def unless_final(ctx, write_after):
    """Call write_after() on leaving the block, but not after a final halt, which ctx.final then records."""
    try:
        yield
    except Halt as h:
        ctx.final = h.final
        raise
    finally:
        if not ctx.final:
            write_after()


def _verdict(result, layer, step, kept=False):
    """error, questions, files or accepted. An accepted output holds every field of the part its step must fill: the
    answers part for an items step, the draft part for any other, or with kept the answers part alone."""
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
    """Returns the exchange's session id. Also charges the call; a moved try of unknown cost is not charged."""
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
