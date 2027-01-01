import functools
import json
import os
import sys
import time
from collections.abc import Callable
from types import SimpleNamespace

from pd.data.files import load_json, save_json, validate
from pd.data.records import add_run
from pd.effects.baseline import BaselineError, tree_state
from pd.effects.models import Models
from pd.effects.system import Git
from pd.render.feed import feed_label
from pd.rules.driver import build_order
from pd.rules.gate import scope
from pd.data.plan import STAGE_FILE, schema, stage_names
from pd.services.gate import Gate, Refused
from pd.services.models import MODELS_TABLE, Routing
from pd.services.pack import pack
from pd.services.packet import packet, relocate
from pd.services.plan_check import check_phase, render_plan
from pd.services.tools import RunTools

REVISERS = ("prepare", "revise")  # the kinds whose calls may edit the plan, its records and build.json apart
REVISE_UNSPLIT = "revise-unsplit"  # settles the records of a revise call that may not split a stage
SUITE_LIMIT = 240  # seconds


class Halt(Exception):
    """reason is a key of the halts' next texts. After a final halt nothing but the halt itself is written or
    restored."""

    def __init__(self, reason: str, detail: str):
        super().__init__(f"{reason}: {detail}")
        self.reason = reason
        self.detail = detail
        self.step: str | None = None
        self.stage: str | None = None
        self.final = False

    def at(self, step: str, stage: str | None) -> "Halt":
        self.step = step
        self.stage = stage
        return self


def context(args, runner, clock, measurer) -> SimpleNamespace:
    """args.build holds build.json's keys. Makes the work folder; RuntimeError when args.repo is in no git
    repository."""
    pdir = os.path.realpath(args.phase_dir)
    plan_dir = os.path.dirname(pdir)
    stamp = time.strftime("%Y%m%dT%H%M%SZ", time.gmtime(clock.now()))
    work = args.work or os.path.join(plan_dir, "runs", os.path.basename(pdir), stamp)
    os.makedirs(work, exist_ok=True)
    found = runner.run(["git", "rev-parse", "--show-toplevel"], args.repo)
    if found.code:
        raise RuntimeError(f"git rev-parse --show-toplevel: {(found.err + found.out).strip()}")
    top = found.out.strip()
    git = Git(top, runner)
    size = load_json(os.path.join(plan_dir, "plan.json"))["size"]["verdict"]
    named = ", ".join(f"`{os.path.join(top, p)}`" for p in args.build["instructions"]) or "none"
    tools = RunTools(os.path.join(plan_dir, "models-available.json"), args.table or MODELS_TABLE, work, clock)
    return SimpleNamespace(
        args=args, plan_dir=plan_dir, pdir=pdir, top=top, work=work, settings={**args.build, "size": size},
        instructions=f"- Project instructions: {named} (the complete list; do not search for others)", runner=runner, clock=clock, git=git,
        gate=Gate(top, pdir, git, runner, measurer), models=Models(runner, clock, top),
        tools=tools, routing=Routing(plan_dir, pdir, args.table, args.allow_fable, work, tools), planning=planning())


def planning() -> SimpleNamespace:
    return SimpleNamespace(packet=packet, pack=pack, check_phase=check_phase, render_plan=render_plan,
                           relocate=relocate)


def say(text: str) -> None:
    """Prints to stderr, each line labelled."""
    label = feed_label("driver")
    print("\n".join(f"{label} {line}" for line in text.split("\n")), file=sys.stderr, flush=True)


def phase_record(ctx) -> dict:
    """Read again on each call."""
    return load_json(os.path.join(ctx.pdir, "phase.json"))["record"]


def changed(ctx) -> list[str]:
    """Leaves out the paths the phase began with (phase.json's preexisting)."""
    kept = set(phase_record(ctx)["preexisting"])
    return [p for p in ctx.git.changed_paths() if p not in kept]


def read_stages(ctx) -> dict:
    """By id, in numeric order."""
    names = sorted(filter(STAGE_FILE.fullmatch, os.listdir(ctx.pdir)),
                   key=lambda n: [int(x) for x in n[:-5].split(".")])
    return {n[:-5]: load_json(os.path.join(ctx.pdir, n)) for n in names}


def file_owners(stages: dict) -> dict:
    """{path: stage id}: several stages may edit a path, and the last of them in build order built it as it is now."""
    owner = {}
    for sid in build_order(stages):
        owner.update({f["path"]: sid for f in stages[sid]["brief"]["files"]})
    return owner


def plan_doc(path: str) -> dict | None:
    """None when it is gone or no JSON object."""
    try:
        doc = load_json(path)
    except ValueError:  # load_json raises ValueError for a missing file too
        return None
    return doc if isinstance(doc, dict) else None


def plan_docs(plan_dir: str) -> dict[str, dict]:
    """{path: content} of every phase.json and stage file of the plan."""
    dirs = [os.path.join(plan_dir, ph["dir"]) for ph in load_json(os.path.join(plan_dir, "plan.json"))["phases"]]
    docs = {}
    for d in dirs:
        names = ["phase.json", *sorted(filter(STAGE_FILE.fullmatch, os.listdir(d)))]
        docs.update({os.path.join(d, n): load_json(os.path.join(d, n)) for n in names})
    return docs


def record_changed(old: dict, doc: dict | None) -> bool:
    """doc is the plan file after the call, None when gone or unreadable, which counts as changed. A stage record's
    items[].answer may differ."""
    return doc is None or _unanswered(doc.get("record")) != _unanswered(old)


def _unanswered(record):
    items = record.get("items") if isinstance(record, dict) else None
    if not isinstance(items, list):
        return record
    return {**record, "items": [{k: v for k, v in i.items() if k != "answer"} if isinstance(i, dict) else i
                                for i in items]}


def settle_records(ctx, docs: dict[str, dict], after: dict[str, dict | None], kind: str) -> bool:
    """Whether a call changed a record of docs, the plan's documents before it; after holds them as the call left them.
    A reviser's changes to records are put back, but a stage file it split stays deleted, its attempts moved to the
    phase's runs."""
    split = [p for p in docs if _is_split(p, docs)] if kind in REVISERS else []
    kept = {p: old for p, old in docs.items() if p not in split}
    if kind in (*REVISERS, REVISE_UNSPLIT):
        _keep_records(kept, after)
    for path in split:  # after _keep_records, which would take the new runs off the phase's record
        _archive_attempts(path, docs[path]["record"].get("attempts", []))
    mark_left(ctx)
    return any(record_changed(old["record"], after[p]) for p, old in kept.items())


def _keep_records(docs, after):
    """Put back the records a reviser's call changed in docs, and each document it removed or broke."""
    for p, old in docs.items():
        right = old if after[p] is None else {**after[p], "record": old["record"]}
        if right != after[p]:
            save_json(p, right)


def _is_split(path, docs):
    """Whether the call replaced the stage file at path as revise-guide.md's split tells it to."""
    brief, record = docs[path]["brief"], docs[path]["record"]
    if os.path.lexists(path) or brief.get("kind") != "internals" or record.get("commit"):
        return False
    folder = os.path.dirname(path)
    created = [p for p in (os.path.join(folder, n) for n in stage_names(folder)) if p not in docs]
    parts = [provides for provides in map(_internals_provides, created) if provides is not None]
    return len(parts) > 1 and _contracts(brief["provides"]) <= set().union(*map(_contracts, parts))


def _internals_provides(path):
    """None for a stage file that is unreadable, malformed or of another kind."""
    brief = (plan_doc(path) or {}).get("brief")
    if not isinstance(brief, dict) or brief.get("kind") != "internals":
        return None
    rule = schema("stage")["properties"]["brief"]["properties"]["provides"]
    return None if validate(brief.get("provides"), rule) else brief["provides"]


def _contracts(provides):
    return {(c["kind"], c["name"], c["shape"]) for c in provides}


def _archive_attempts(stage_path, attempts):
    path = os.path.join(os.path.dirname(stage_path), "phase.json")
    declared = schema("phase")["properties"]["record"]["properties"]["runs"]["items"]["properties"]
    keys = declared.keys() - {"routed"}  # a run's routed needs a figure that an attempt's lacks
    runs = [{**{k: v for k, v in x.items() if k in keys}, "stage": "split-attempt", "result": "split-attempt"}
            for x in attempts]
    save_json(path, functools.reduce(add_run, runs, load_json(path)))


def plan_check(ctx) -> str | None:
    """The phase check's lines when it fails, else None."""
    code, out = ctx.planning.check_phase(ctx.plan_dir, ctx.top, phase_number(ctx))
    return "\n".join(out) if code else None


def phase_errors(ctx) -> list[dict]:
    """The phase check's errors as problems."""
    code, out = ctx.planning.check_phase(ctx.plan_dir, ctx.top, phase_number(ctx))
    if code != 1:  # 2: the plan could not be read, its lines plain text
        return [{"file": "", "where": "plan-check", "msg": x} for x in out] if code else []
    return [x for x in map(json.loads, out[:-1]) if x["level"] == "error"]


def list_files(plan_dir: str, phase: str, asked: list[dict], check: Callable[[], list[dict]],
               stage_file: str | None = None) -> list[dict]:
    """Adds the files of a files_request to phase in plan.json, and to the stage file when given. Returns check()'s
    problems with them listed; with any, both files are put back."""
    path = os.path.join(plan_dir, "plan.json")
    held = {p: load_json(p) for p in (path, stage_file) if p}
    save_json(path, {**held[path], "phases": [_with_asked(ph, asked, ("path", "action", "lines"))
                                              if ph["phase"] == phase else ph for ph in held[path]["phases"]]})
    if stage_file:
        named = [{**x, "role": x["why"]} for x in asked]
        brief = _with_asked(held[stage_file]["brief"], named, ("path", "action", "role", "lines"))
        save_json(stage_file, {**held[stage_file], "brief": brief})
    problems = check()
    for p, doc in held.items() if problems else ():
        save_json(p, doc)
    return problems


def list_for_brief(ctx, sid: str, asked: list[dict]) -> list[dict]:
    """The problems of a brief's files_request, for its next try: each path, listed or not, then why it was not."""
    path = os.path.join(ctx.pdir, f"{sid}.json")
    errors = list_files(ctx.plan_dir, phase_number(ctx), asked, lambda: phase_errors(ctx), path)
    now = "not listed, for the errors that follow" if errors else "now in the stage's files"
    return [{"file": x["path"], "where": sid, "kind": "files-request", "msg": f"asked to {x['action']} it: {now}. "
             f"Reason given: {x['why']}"} for x in asked] + errors


def _with_asked(entry, asked, keys):
    have = {f["path"] for f in entry.get("files", [])}
    new = {x["path"]: {k: x[k] for k in keys} for x in asked if x["path"] not in have}
    return {**entry, "files": [*entry.get("files", []), *new.values()]}


def phase_number(ctx) -> str:
    """As plan.json has it, such as "05"."""
    phases = load_json(os.path.join(ctx.plan_dir, "plan.json"))["phases"]
    return next(p["phase"] for p in phases if p["dir"] == os.path.basename(ctx.pdir))


def utc(seconds: float) -> str:
    """seconds is counted from the epoch."""
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(seconds))


def gated(what: str, fn, *args):
    """fn(*args); its errors become halts: brief-changed for a refusal with exit 5, build-error naming what for any
    other."""
    try:
        return fn(*args)
    except (OSError, ValueError, RuntimeError) as e:  # Refused and Declined are ValueErrors
        if isinstance(e, Refused) and e.code == 5:
            raise Halt("brief-changed", str(e).strip()) from e
        raise Halt("build-error", f"{what}: {last_line(str(e))}") from e


def guarded(fn, *args):
    """fn(*args); a BaselineError becomes a final build-error halt naming its paths, the recovery and the backup."""
    try:
        return fn(*args)
    except BaselineError as e:
        kept = f"; copies from before the call are kept in {e.backup}" if e.backup else ""
        raise _final(f"{e}; restore these paths before running again: {', '.join(e.paths) or 'none'}{kept}") from e


def _final(detail):
    halt = Halt("build-error", detail)
    halt.final = True
    return halt


def mark_left(ctx) -> None:
    """Keeps the tree's state, so that claim can tell the user's later edits from the driver's."""
    ctx.left = gated("claim", tree_state, ctx.git)


def claim(ctx) -> None:
    """Add the paths changed since mark_left to the phase's preexisting ones, as the user's; a final build-error halt
    when a path's ownership is unclear. Does nothing before the first mark_left."""
    left = getattr(ctx, "left", None)
    if left is None:
        return
    now = gated("claim", tree_state, ctx.git)
    moved = [p for p in sorted({*now, *left}) if now.get(p) != left.get(p) and not _in_work(ctx, p)]
    edited = scope(moved, {"files": []}, False, [], plan_rel(ctx))[0]
    if not edited:
        return
    unclear = gated("claim", ctx.gate.claim, edited, list(left))
    if unclear:
        raise _final(f"changed between two calls: {', '.join(unclear)}; each is a file of a stage not yet built or was "
                     "left changed by an earlier call, so whose change it is cannot be told, and nothing was restored; "
                     "keep a copy of your edits, settle these paths and run again")
    say(f"kept as your edits: {', '.join(edited)}")
    ctx.left = now


def _in_work(ctx, path):
    """As for the baseline, a work folder that holds the plan is not left out."""
    work = os.path.relpath(os.path.realpath(ctx.work), ctx.top) + "/"
    return (path + "/").startswith(work) and not (plan_rel(ctx) + "/").startswith(work)


def restore(ctx, paths: list[str] | None = None) -> None:
    """Put paths back as HEAD has them; None: every changed path but the plan's, the caches and the preexisting
    ones."""
    if paths is None:
        kept = {"files": [{"path": p} for p in phase_record(ctx).get("preexisting", [])]}
        paths = scope(ctx.git.changed_paths(), kept, False, False, plan_rel(ctx))[0]
    for line in ctx.git.restore(paths):
        say(line)


def plan_rel(ctx) -> str:
    return os.path.relpath(ctx.plan_dir, ctx.top)


def last_line(text: str) -> str:
    lines = [x for x in text.splitlines() if x.strip()]
    return lines[-1].strip() if lines else ""


def suite_on_edits(ctx):
    """Return failure text or None. A timeout counts as failure even with exit 0."""
    entry, lines = run_suite(ctx, "edits")
    return suite_result(entry, lines) if entry["exit"] or entry.get("timed_out") else None


def run_suite(ctx, when: str, command: str | None = None) -> tuple[dict, list[str]]:
    """(the run's entry, the last 60 lines of its output). Adds the entry to phase.json's record."""
    entry, lines = execute_suite(ctx, when, command or ctx.settings["suite"])
    path = os.path.join(ctx.pdir, "phase.json")
    doc = load_json(path)
    save_json(path, {**doc, "record": {**doc["record"], "suite": [*doc["record"].get("suite", []), entry]}})
    mark_left(ctx)  # what the suite wrote is no edit of the user's
    return entry, lines


def execute_suite(ctx, when: str, command: str) -> tuple[dict, list[str]]:
    """Return the entry and output tail so a trial can restore its writes before recording the result."""
    label, shell = feed_label("suite"), command
    print(f"{label} $ {shell}", file=sys.stderr, flush=True)
    started, begun = utc(ctx.clock.now()), ctx.clock.monotonic()
    proc, lines = ctx.runner.spawn(["sh", "-c", shell], ctx.top, None, None), []
    for line in (x.rstrip("\r\n") for x in proc.lines(60.0, until=begun + SUITE_LIMIT) if x is not None):
        print(f"{label} {line}", file=sys.stderr, flush=True)
        lines = [*lines[-59:], line]
    timed_out = proc.expired()
    if timed_out:
        proc.stop_group()
    code = proc.wait()
    print(f"{label} exit {code}", file=sys.stderr, flush=True)
    entry = {"started": started, "seconds": round(ctx.clock.monotonic() - begun), "exit": code,
             "head": "" if when == "edits" else ctx.git.head(), "when": when,
             **({"timed_out": True} if timed_out else {})}
    outcome = "passed" if not code else f"failed, exit {code}"
    say("suite: " + ("timed out" if timed_out else outcome))
    return entry, lines


def suite_result(entry: dict, lines: list[str]) -> str:
    if entry.get("timed_out"):
        ended = f"timed out after {entry['seconds']}s"
    elif entry["exit"]:
        ended = f"failed, exit {entry['exit']}"
    else:
        return f"Suite: passed in {entry['seconds']}s"
    return "\n".join([f"Suite: {ended}; the end of its output:", "", "```", *lines, "```"])
