"""A driver model call, its inputs and retries, the plan-files guard, and the record, patch and handoff kept of a try."""

import contextlib
import os
import re
import sys
import threading
import time
from types import SimpleNamespace

from pd.data.agents import AGENTS
from pd.data.files import load_json, save_json, validate
from pd.data.settings import load_settings
from pd.effects.models import UNKNOWN, write_inputs
from pd.effects.sessions import session_log
from pd.effects.usage import tool_refusal
from pd.rules import routing as rules
from pd.rules.driver import call_verdict
from pd.rules.gate import scope
from pd.rules.load import needs
from pd.rules.split import choice_line, moved_line, run_tool
from pd.rules.tiers import highest
from pd.data.plan import STAGE_FILE, call_schema
from pd.render.call_report import report_text
from pd.render.feed import feed_label
from pd.render.inputs import prompt_inputs
from pd.services.gate import RUNS
from pd.services.inputs import call_inputs
from pd.services.load import by_driver, dimensions
from pd.services.models import prompt_tokens, stage_load
from pd.services.split import choose_tool, pin_tool, tool_rows
from pd.services.run_context import Halt, gated, last_line, phase_number, phase_record, plan_rel, read_stages, restore, say, utc

COUNTS = ("beyond_pack", "test_runs", "output_tokens", "model_seconds")
PIN_KEYS = {"build": "stage_pairs", "review": "review_pair", "plan": "plan_pair", "outline": "outline_pair"}
# the kinds whose calls end with a checked structured report
SCHEMA_KINDS = frozenset({"build", "fix", "prepare", "revise", "conformance", "structure", "test-writer",
                          "test-reviewer"})


def reroute(ctx, label: str, pair: dict, refusal: dict) -> dict:
    """Mark the refused tool out, announce the move and reroute its asked work, keeping caller keys."""
    tool, reason = pair["tool"], refusal["reason"]
    ctx.tools.mark_out(tool, reason, refusal["resets_at"])
    until = ctx.tools.status()[tool].until
    routed = route(ctx, **pair["asked"], held=tool)
    say(moved_line(label, tool, reason, until, routed))
    return pair | routed


def refused(ctx, tool: str, exit: int, folder: str, stalls: int) -> dict | None:
    """tool_refusal's answer; a stall after stalls earlier ones is a refusal too while the other tool is not out."""
    refusal = tool_refusal(tool, exit, folder)
    if refusal or exit != 7 or not stalls:
        return refusal
    free = [name for name, status in ctx.tools.status().items() if name != tool and status.reason is None]
    return {"reason": "stalled", "resets_at": None, "message": "the call stalled twice"} if free else None


def call_folder(work: str, label: str) -> str:
    """The next call folder in work: numbered by the entries named NN-..., so the run's claude-config shifts no
    number."""
    count = sum(1 for name in os.listdir(work) if re.match(r"\d+-", name))
    return os.path.join(work, f"{count + 1:02d}-{label}")


def call(ctx, ask: dict, pair: dict) -> dict:
    """One model call for ask (label, kind, sid, extra, keep_briefs, what, flags, session?: the pair's session key for
    Models.call, moved_extra: extra lines for a new session after a move, and prepared: call_inputs' result when
    the caller built it to route the call) on pair: {exit, tokens,
    cost, report (the checked report.json, None for a kind given no schema or a call cut short), feedback?, stderr,
    edited, folder, started, seconds, session (the attempt session, None with no session), denied (the denied paths
    it reached), pair (the pair that ran), ...counts}.

    A first stall is undone, recorded as what with flags, and rerun. A refusal, and a second stall while the other
    tool is not out, is undone and rerouted, starting a new session if one was requested.
    Raises Halt stalled, no-tool, or record-changed when the call changed a record."""
    record = ask.get("prepared") or call_inputs(ctx, ask["sid"], ask["kind"], ask["extra"])
    inputs, reference, handoffs = prompt_inputs(record, ask["kind"], ask["sid"])
    folder = call_folder(ctx.work, ask["label"])
    schema = {"json_schema": call_schema(ask["kind"])} if ask["kind"] in SCHEMA_KINDS else {}
    session = {"session": ask["session"]} if ask.get("session") else {}
    job = {**ask, "inputs": inputs, "reference": reference, "folder": folder,
           "pair": pair | schema | session,
           "record": record, "handoffs": handoffs}
    present = _plan_files(ctx.plan_dir)
    marked = _unmarked(ctx) if ask["kind"] in ("prepare", "revise") else {}
    say(choice_line(ask["label"], pair["split"], pair.get("preference")))
    try:
        (result, timed, job), before = _tries(ctx, job, present)
        records, briefs = _guard(before, ask["keep_briefs"])
    finally:
        _remarked(marked)
    added = sorted(_plan_files(ctx.plan_dir) - present) if ask["keep_briefs"] else []  # the reviser may add stages
    restore(ctx, [os.path.relpath(p, ctx.top) for p in added])
    if records:
        raise Halt("record-changed",
                   f"the {ask['label']} call changed a record; its directions: {AGENTS[ask['kind']][0]}")
    with open(os.path.join(folder, "stderr.txt")) as f:
        stderr = last_line(f.read())
    pair = job["pair"]
    return {"exit": result.exit, "tokens": result.tokens, "cost": result.cost, "stderr": stderr,
            "edited": briefs or bool(added), "folder": folder, "session": _session(pair, result, folder), **timed,
            "denied": result.denied, "pair": pair, **_counts(result),
            **_reported(ask, result, folder)}


def _session(pair, result, folder):
    """The attempt session of the call: {id, mode, from: a fork's parent id read from its after folder, folder};
    None with no session asked or none reported."""
    asked = pair.get("session")
    if not (asked and result.session_id):
        return None
    parent = load_json(os.path.join(asked["after"], "session.json")).get("id") if asked["mode"] == "fork" else None
    return {"id": result.session_id, "mode": asked["mode"], "from": parent, "folder": folder}


def fork_ask(ctx, sid: str, pair: dict) -> dict:
    """A fix's ask session (D8): a fork of the stage's last accepted build when pair's tool, model and effort are that
    build's and its session file is found, else none."""
    builds = [x for x in read_stages(ctx)[sid]["record"].get("attempts", [])
              if not x["fix"] and x["result"] == "accepted"]
    last = (builds or [{}])[-1]
    session = last.get("session") or {}
    same = all(last.get(k) == pair[k] for k in ("tool", "model", "effort"))
    kept = session.get("id") and session_log(ctx.models.config, pair["tool"], session["id"])
    return {"session": {"mode": "fork", "after": session["folder"]}} if same and kept else {}


def _reported(ask, result, folder):
    """The call's report fields: a schema kind's exit-0 output checked where it enters, report.json and report.md
    written for an accepted one, exit 1 and the stderr line naming report.json otherwise; no report for any other
    kind or a call cut short."""
    if ask["kind"] not in SCHEMA_KINDS or result.exit != 0:
        return {"report": None}
    output = result.structured
    if output is None:
        return {"exit": 1, "report": None,
                "stderr": f"the {ask['label']} call exited 0 without its structured report (report.json)"}
    problems = validate(output, call_schema(ask["kind"]))
    if problems:
        field, problem = problems[0]
        return {"exit": 1, "report": None,
                "stderr": f"the {ask['label']} call's report.json fails its schema: {field}: {problem}"}
    save_json(os.path.join(folder, "report.json"), output)
    with open(os.path.join(folder, "report.md"), "w") as f:
        f.write(report_text(ask["kind"], output))
    return {"report": output, **({"feedback": output["process"]} if output.get("process") else {})}


def _tries(ctx, job, present):
    """((result, timing, job), the guard's baseline) of the call's last try."""
    folder = job["folder"]
    before, stalls, refusals = _plan_docs(ctx.plan_dir), 0, 0
    earlier = 0  # the stalls on the tools the call has left
    while True:
        os.makedirs(folder)
        result, timed = _one(ctx, job)
        pair = job["pair"]
        refusal = refused(ctx, pair["tool"], result.exit, folder, stalls - earlier)
        verdict = call_verdict(result.exit, stalls - earlier, result.exit == 10, refusal)
        if verdict == "done":
            return (result, timed, job), before
        _undo(ctx, before, present)
        if verdict == "moved":
            refusals, earlier = refusals + 1, stalls
            os.rename(folder, f"{folder}.rejected-{refusals}")  # kept beside the rerun's folder
            why = f"{job['label']}: {pair['tool']} {refusal['reason']}"
            record_charged(ctx, "moved", pair, {"exit": result.exit, "tokens": result.tokens, "cost": result.cost,
                                               "why": why, **timed, **_counts(result)}, {})
            before = _plan_docs(ctx.plan_dir)
            job = _moved_job(ctx, job, refusal)
            continue
        # recorded after the undo, which puts the plan's files back as they were
        record_charged(ctx, job["what"], job["pair"], {"exit": result.exit, "tokens": UNKNOWN, "cost": UNKNOWN,
                                                       **timed, **_counts(result)}, job["flags"])
        before = _plan_docs(ctx.plan_dir)  # the guard's baseline now holds that record
        _stall_halt(job, verdict, stalls - earlier)
        stalls += 1
        os.rename(folder, f"{folder}.stalled-{stalls}")  # kept beside the rerun's folder


def _moved_job(ctx, job, refusal):
    pair = reroute(ctx, job["label"], job["pair"], refusal)
    if pair.get("session"):
        pair = {**pair, "session": {"mode": "new"}}
    if not job.get("moved_extra"):
        return {**job, "pair": pair}
    record = call_inputs(ctx, job["sid"], job["kind"], [*job["extra"], *job["moved_extra"]])
    inputs, reference, handoffs = prompt_inputs(record, job["kind"], job["sid"])
    return {**job, "pair": pair, "record": record, "inputs": inputs, "reference": reference, "handoffs": handoffs}


def _one(ctx, job):
    """One try of the call, its progress.log followed into the feed: (CallResult, {started, seconds})."""
    label, pair, folder = _feed_label(ctx, job), job["pair"], job["folder"]
    print(f"{label} {pair['model']} {pair['effort']}, cap ${pair['cap_usd']}; progress: {folder}/progress.log",
          file=sys.stderr, flush=True)
    started, begun = utc(ctx.clock.now()), ctx.clock.monotonic()
    _save_inputs(ctx, job, started)
    with following(label, folder):
        result = ctx.models.call(job["kind"], job["inputs"], job["reference"], pair, folder, call_limits())
    return result, {"started": started, "seconds": round(ctx.clock.monotonic() - begun)}


def _feed_label(ctx, job):
    """The call's feed label: its recorded label, scoped to its stage or else the run's phase unless the label holds
    the scope already."""
    scope = job["sid"] or phase_number(ctx)
    held = scope in job["label"].split("-")
    return feed_label(job["label"], None if held else scope, job["pair"]["model"], job["pair"]["effort"])


def _save_inputs(ctx, job, started):
    """Write the try's inputs.json: the record with the call's metadata and the sizes of its parts."""
    folder, pair, reference = job["folder"], job["pair"], job["reference"]
    # write_inputs' text is inputs.md's whole content; Models.call writes the same files again
    prompt = write_inputs(folder, job["inputs"], reference)
    meta = {"label": job["label"], "kind": job["kind"], "stage": job["sid"], "model": pair["model"],
            "effort": pair["effort"], "commit": ctx.git.head(), "started": started}
    sizes = {"prompt": len(prompt), "reference": None if reference is None else len(reference),
             "handoffs": len(job["handoffs"])}
    save_json(os.path.join(folder, "inputs.json"), {"call": meta, **job["record"], "sizes": sizes})


def _stall_halt(job, verdict, stalls):
    if verdict == "rerun":
        return
    path = os.path.join(job["folder"], "stall.md")
    with open(path) as f:
        why = f.readline().strip()
    # a background task or hung commands would only stall again
    twice = " twice" if stalls else ""
    raise Halt("stalled", f"the {job['label']} call stalled{twice}: {why}; see {path}")


def call_limits() -> dict:
    """Seconds without progress per watchdog state, from claude-build.sh's variables and their defaults."""
    stall = float(os.environ.get("CLAUDE_BUILD_STALL", "300"))
    task = float(os.environ.get("CLAUDE_BUILD_TASK_STALL", "1800"))
    # CLAUDE_BUILD_BASH_MAX is a test hook: Claude Code's own command timeout, 600 s at most
    bash = float(os.environ.get("CLAUDE_BUILD_BASH_MAX", "600"))
    return {"background": task, "command": bash + stall, "model": stall, "hung": task}


@contextlib.contextmanager
def following(label, folder):
    """Follow the call folder's progress.log into the feed, each line after the feed label label, while the block
    runs, then to the file's end."""
    done = threading.Event()
    watcher = threading.Thread(target=_follow, args=(label, os.path.join(folder, "progress.log"), done), daemon=True)
    watcher.start()
    try:
        yield
    finally:
        done.set()
        watcher.join()


def _follow(label, path, done):
    """Print the call's progress.log lines to stderr as they are written, until done is set and the file is read
    to its end."""
    while not os.path.exists(path):
        if done.wait(0.5) and not os.path.exists(path):
            return
    with open(path, "rb") as f:
        pending = b""
        while True:
            chunk = f.read()
            if not chunk and done.is_set():
                return
            if not chunk:
                time.sleep(0.5)
            *lines, pending = (pending + chunk).split(b"\n")
            for line in lines:
                print(f"{label} {line.decode()}", file=sys.stderr, flush=True)


def record_charged(ctx, what: str, pair: dict, res: dict, flags: dict) -> dict:
    """Record the call as what, with the load of a build or fix. Charge premium cost, or the cap for an unpriced stall."""
    report = res.get("report")
    why = _report_why(report) if report and what in RUNS else res.get("why")
    cost = _number(res["cost"])
    unpriced_move = what == "moved" and cost is None
    args = SimpleNamespace(  # build-check.py record's options
        phase_dir=ctx.pdir, stage=what, repo=ctx.top, tool=pair["tool"], model=pair["model"], effort=pair["effort"],
        exit_code=res["exit"], tokens=_number(res["tokens"]), cost=cost,
        cap=None if unpriced_move else _number(pair["cap_usd"]), tool_calls=None, premium=bool(pair["premium"]),
        fix=flags.get("fix", False), fix_tests=flags.get("fix_tests", []), live=True,
        seconds=res["seconds"], started=res["started"], feedback=res.get("feedback"), why=why or None,
        reuse=os.path.join(res["folder"], "checks.json") if "folder" in res else None,
        routed={"name": pair["name"], "needs": pair["load"]["needs"], "dims": pair["load"]["dims"]}
        if what not in RUNS and "load" in pair else None, session=res.get("session"), split=pair.get("split"),
        **{k: res.get(k) for k in COUNTS})
    # a build's or fix's try says when its checks start; a review, prepare or revise run has none
    on_checks = None if what in RUNS else lambda: say(f"stage {what}: checks")
    logged = gated("record", ctx.gate.record, args, on_checks)
    if what not in RUNS:
        outside = f", outside: {', '.join(logged['outside'])}" if logged["outside"] else ""
        say(f"stage {what}: {logged['result']}{outside}")
    if not unpriced_move:
        ctx.routing.charge(pair, cost, what)
    return logged


def _report_why(report):
    """A gate record's why from a checked report: a review's verdict and blocking count, a test writer's counts, a test
    reviewer's verdict counts, else its reason or result."""
    if "verdict" in report:
        blocking = sum(f["severity"] == "blocking" for f in report["findings"])
        return f"{report['verdict']}, {blocking} blocking"
    if "covered" in report:
        return " ".join(f"{name} {len(report[key])}" for name, key in
                        (("written", "tests"), ("covered", "covered"), ("skipped", "skipped"), ("failing", "failing")))
    if "tests" in report:  # a test reviewer's report: tests but no covered, reason or result
        verdicts = [t["verdict"] for t in report["tests"]]
        return " ".join(f"{v} {verdicts.count(v)}" for v in ("keep", "cut", "remove"))
    return (report["reason"] or {}).get("why") or report["result"]


def keep_patch(ctx, folder: str, paths: list[str]) -> str | None:
    """Write failed.patch into folder: the diff from HEAD of the paths outside the plan folder, new files
    included; its path, None when no path is left."""
    kept = scope(paths, {"files": []}, False, [], plan_rel(ctx))[0]
    if not kept:
        return None
    path = os.path.join(folder, "failed.patch")
    with open(path, "w") as f:
        f.write(ctx.git.patch("HEAD", kept))
    return path


def keep_handoff(ctx, res: dict, failed: bool = False) -> None:
    """Keep the call's handoff as handoff.json in its folder: every line of the folder's report.json handoff with
    its writer's metadata from inputs.json; a call without a report, or with an empty list, keeps none. The
    50-line cut applies when later inputs are rendered."""
    path = os.path.join(res["folder"], "report.json")
    # the folder's report, not res's: a committed try's res carries only its folder
    section = load_json(path)["handoff"] if os.path.exists(path) else None
    if section:
        _save_handoff(ctx, res["folder"], {"failed": failed, "lines": section})


def _save_handoff(ctx, folder, kept):
    """Write folder's handoff.json: kept's failed flag and lines with the call's metadata; the phase is the run's,
    as a --work folder may lie outside the plan's runs."""
    meta = load_json(os.path.join(folder, "inputs.json"))["call"]
    save_json(os.path.join(folder, "handoff.json"), {
        "folder": os.path.relpath(folder, ctx.plan_dir), "label": meta["label"], "phase": phase_number(ctx),
        "stage": meta["stage"], "model": meta["model"], "effort": meta["effort"], "commit": meta["commit"], **kept})


def stage_pair(ctx, sid: str, stage: dict, inputs: list[str], steps: dict, found=None) -> dict:
    """Route the stage's build or fix and keep the load computed from its brief and inputs."""
    attempts = read_stages(ctx)[sid]["record"].get("attempts", [])
    held = run_tool(attempts[-1]) if attempts else None
    text = "\n".join(inputs)
    load = stage_load(stage, ctx.git, phase_record(ctx)["start_commit"], text, found)
    request = {**steps, "change_lines": load["dims"]["change_lines"], "prompt_tokens": prompt_tokens(text)}
    return {**route(ctx, "build", load["needs"], request, held=held), "load": load}


def prepare_needs(ctx) -> dict:
    """The highest of each need of the phase's stages at its start commit, as the conformance review computes them."""
    base = phase_record(ctx)["start_commit"]
    return highest([needs(dimensions(s["brief"], ctx.git, base, by_driver(s))) for s in read_stages(ctx).values()])


def premium_pair(ctx) -> dict | None:
    """The top pair when a stage's second practice revision may take it, else None: premium_reviser is on and no
    revise of the phase ran on that pair; Fable within its weekly room."""
    if not load_settings(ctx.top, ctx.plan_dir)["premium_reviser"]:
        return None
    pair = route(ctx, "top", {}, {})
    runs = phase_record(ctx).get("runs", [])
    used = any(x["stage"] == "revise" and (x["model"], x["effort"]) == (pair["model"], pair["effort"]) for x in runs)
    return None if used else pair


def route(ctx, role: str, needs: dict, steps: dict, held: str | None = None) -> dict:
    """Choose the call's tool and route its work, keeping the original request for rerouting."""
    routed_role = rules.ROUTED_AS.get(role, role)
    pin = steps.get("pinned")
    configured = pin if steps.get("pin_from", "build.json") == "build.json" else None
    preference = _preference(ctx, routed_role, configured)
    tool, split = choose_tool(ctx, routed_role, configured, held)
    pin_on = preference[1] if configured else held
    routed_steps = steps
    if pin and tool != pin_on:
        routed_steps = {k: v for k, v in steps.items() if k not in ("pinned", "pin_from")}
    pair = gated("route", ctx.routing.route, routed_role, needs, routed_steps, tool)
    return {**pair, "asked": {"role": role, "needs": needs, "steps": steps}, "split": split, "preference": preference}


def _preference(ctx, role, pin):
    if pin is not None:
        key = PIN_KEYS[role]
        tool = pin_tool(tool_rows(ctx), pin)
        if tool is None:
            raise Halt("build-error", f"route: {key} {pin!r} is not an offered row")
        return key, tool
    tool = ctx.settings.get("build_tool") if role == "build" else None
    return ("build_tool", tool) if tool else None


def _undo(ctx, before, present):
    """Put the plan's documents back as they were before the call and remove what it changed in the repository."""
    for p, doc in before.items():
        save_json(p, doc)
    restore(ctx, [os.path.relpath(p, ctx.top) for p in sorted(_plan_files(ctx.plan_dir) - present)])
    restore(ctx)


def _unmarked(ctx):
    """Take brief_by off every stage of the phase for a model call that may rewrite briefs: {path: the brief
    that held it}. This happens before the call and not in _guard after it (D10): the reviser runs plan-check on the
    phase during its call, and with the mark still on disk that check would judge a rewritten brief as the driver's
    and disagree with the driver's check after the call."""
    marked = {}
    for sid, stage in read_stages(ctx).items():
        if "brief_by" in stage["record"]:
            path = os.path.join(ctx.pdir, f"{sid}.json")
            marked[path] = stage["brief"]
            save_json(path, {**stage, "record": {k: v for k, v in stage["record"].items() if k != "brief_by"}})
    return marked


def _remarked(marked):
    """Put brief_by back on each stage of marked whose brief the call left as it was."""
    for path, brief in marked.items():
        stage = _doc(path)
        if stage is not None and stage.get("brief") == brief:
            save_json(path, {**stage, "record": {**stage["record"], "brief_by": "driver"}})


def _guard(before, keep_briefs):
    """Undo what a model call may not change in the plan: (a record changed, a brief changed and was restored).

    keep_briefs keeps the briefs as they were (a builder), else as the call left them (the reviser)."""
    after = {p: _doc(p) for p in before}
    for p, old in before.items():
        new = after[p]
        right = old if new is None or keep_briefs else {**new, "record": old["record"]}
        if right != new:
            save_json(p, right)
    records = any(_record_changed(old["record"], after[p]) for p, old in before.items())
    briefs = keep_briefs and any(after[p] is not None and after[p].get("brief") != old["brief"]
                                 for p, old in before.items())
    return records, briefs


def _record_changed(old: dict, doc: dict | None) -> bool:
    """Whether doc, the plan file after the call (None: gone or unreadable), holds a record other than old, a stage
    record's items[].answer apart."""
    return doc is None or _unanswered(doc.get("record")) != _unanswered(old)


def _unanswered(record):
    items = record.get("items") if isinstance(record, dict) else None
    if not isinstance(items, list):
        return record
    return {**record, "items": [{k: v for k, v in i.items() if k != "answer"} if isinstance(i, dict) else i
                                for i in items]}


def _doc(path):
    try:
        doc = load_json(path)
    except ValueError:  # load_json raises ValueError for a missing file too
        return None
    return doc if isinstance(doc, dict) else None


def _plan_docs(plan_dir):
    """{path: content} of every phase.json and stage file of the plan."""
    dirs = [os.path.join(plan_dir, ph["dir"]) for ph in load_json(os.path.join(plan_dir, "plan.json"))["phases"]]
    docs = {}
    for d in dirs:
        names = ["phase.json", *sorted(filter(STAGE_FILE.fullmatch, os.listdir(d)))]
        docs.update({os.path.join(d, n): load_json(os.path.join(d, n)) for n in names})
    return docs


def _plan_files(plan_dir):
    """Every file under the plan folder but the driver's logs under runs/."""
    runs = os.path.join(plan_dir, "runs")
    found = set()
    for d, _, names in os.walk(plan_dir):
        if not (d + "/").startswith(runs + "/"):
            found |= {os.path.join(d, n) for n in names}
    return found


def _counts(result):
    return {k: getattr(result, k) for k in COUNTS if isinstance(getattr(result, k), int)}


def _number(value):
    return None if value in (None, UNKNOWN) else float(value)
