"""The context the driver's steps share: the run's folders, effects and services, its halts and its restore."""

import os
import sys
import time
from types import SimpleNamespace

from pd.data.files import load_json, save_json
from pd.effects.baseline import BaselineError, tree_state
from pd.effects.models import Models
from pd.effects.system import Git
from pd.render.feed import feed_label
from pd.rules.driver import build_order
from pd.rules.gate import scope
from pd.rules.review import suite_reused
from pd.data.plan import STAGE_FILE
from pd.services.gate import Gate, Refused
from pd.services.models import MODELS_TABLE, Routing
from pd.services.pack import pack
from pd.services.packet import packet, relocate
from pd.services.plan_check import check_phase, render_plan
from pd.services.tools import RunTools


class Halt(Exception):
    """A halt of the run: reason (a key of the halts' next texts), its detail, the step and stage it stopped at
    when known, and whether it is final: nothing but the halt itself is written or restored after it."""

    def __init__(self, reason: str, detail: str):
        super().__init__(f"{reason}: {detail}")
        self.reason = reason
        self.detail = detail
        self.step: str | None = None
        self.stage: str | None = None
        self.final = False

    def at(self, step: str, stage: str | None) -> "Halt":
        """This halt, placed at step and stage."""
        self.step = step
        self.stage = stage
        return self


def context(args, runner, clock, measurer) -> SimpleNamespace:
    """The run's context from the command's parsed arguments, args.build holding build.json's keys; the work
    folder is made. Each effect and service may be replaced by a fake after."""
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
    named = ", ".join(f"`{os.path.join(top, p)}`" for p in args.build["instructions"]) or "none"
    tools = RunTools(os.path.join(plan_dir, "models-available.json"), args.table or MODELS_TABLE, work, clock)
    return SimpleNamespace(
        args=args, plan_dir=plan_dir, pdir=pdir, top=top, work=work, settings=args.build,
        instructions=f"- Project instructions: {named}", runner=runner, clock=clock, git=git,
        gate=Gate(top, pdir, git, runner, measurer), models=Models(runner, clock, top),
        tools=tools, routing=Routing(plan_dir, pdir, args.table, args.allow_fable, work, tools), planning=planning())


def planning() -> SimpleNamespace:
    """The pd planning services the driver calls in-process: packet, pack, check_phase, render_plan and relocate."""
    return SimpleNamespace(packet=packet, pack=pack, check_phase=check_phase, render_plan=render_plan,
                           relocate=relocate)


def say(text: str) -> None:
    """Print text to stderr as driver feed lines, each line labelled."""
    label = feed_label("driver")
    print("\n".join(f"{label} {line}" for line in text.split("\n")), file=sys.stderr, flush=True)


def phase_record(ctx) -> dict:
    """The record of phase.json, as it is now."""
    return load_json(os.path.join(ctx.pdir, "phase.json"))["record"]


def changed(ctx) -> list[str]:
    """The paths changed now but the ones the phase began with (phase.json's preexisting)."""
    kept = set(phase_record(ctx)["preexisting"])
    return [p for p in ctx.git.changed_paths() if p not in kept]


def read_stages(ctx) -> dict:
    """The phase's stage files by id, in numeric order."""
    names = sorted(filter(STAGE_FILE.fullmatch, os.listdir(ctx.pdir)),
                   key=lambda n: [int(x) for x in n[:-5].split(".")])
    return {n[:-5]: load_json(os.path.join(ctx.pdir, n)) for n in names}


def file_owners(stages: dict) -> dict:
    """{path: the stage owning it}: several stages may edit a path, and the last of them in build order built it as it
    is now."""
    owner = {}
    for sid in build_order(stages):
        owner.update({f["path"]: sid for f in stages[sid]["brief"]["files"]})
    return owner


def plan_doc(path: str) -> dict | None:
    """The plan's document at path; None when it is gone or no JSON object."""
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
    """Whether doc, the plan file after the call (None: gone or unreadable), holds a record other than old, a stage
    record's items[].answer apart."""
    return doc is None or _unanswered(doc.get("record")) != _unanswered(old)


def _unanswered(record):
    items = record.get("items") if isinstance(record, dict) else None
    if not isinstance(items, list):
        return record
    return {**record, "items": [{k: v for k, v in i.items() if k != "answer"} if isinstance(i, dict) else i
                                for i in items]}


def plan_check(ctx) -> str | None:
    """The phase check's lines when it fails, else None."""
    code, out = ctx.planning.check_phase(ctx.plan_dir, ctx.top, phase_number(ctx))
    return "\n".join(out) if code else None


def phase_number(ctx) -> str:
    """The phase's number in plan.json, such as "05"."""
    phases = load_json(os.path.join(ctx.plan_dir, "plan.json"))["phases"]
    return next(p["phase"] for p in phases if p["dir"] == os.path.basename(ctx.pdir))


def utc(seconds: float) -> str:
    """seconds since the epoch as the records' UTC time."""
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(seconds))


def gated(what: str, fn, *args):
    """fn(*args); its errors become halts as build-check.py's exits did: brief-changed for a refusal with exit 5,
    build-error naming what for any other."""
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
    """Keep the tree's state as the one the driver's last step or call left."""
    ctx.left = gated("claim", tree_state, ctx.git)


def claim(ctx) -> None:
    """Add the paths changed since mark_left to the phase's preexisting ones, as the user's; a final build-error halt
    when a path's ownership is unclear. Nothing before the first mark_left."""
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
    """Whether path lies in the work folder; as for the baseline, one that holds the plan is not left out."""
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
    """The plan folder relative to the repository."""
    return os.path.relpath(ctx.plan_dir, ctx.top)


def last_line(text: str) -> str:
    """The last non-blank line of text, trimmed; empty when there is none."""
    lines = [x for x in text.splitlines() if x.strip()]
    return lines[-1].strip() if lines else ""


def suite_after_fixes(ctx, _args):
    """The suite after the fixes, unless a passing run on HEAD is reused: {failed: its result, or None}."""
    if suite_reused(phase_record(ctx).get("suite", []), ctx.git.head()):
        return {"failed": None}
    say("suite: after fixes")
    entry, lines = _run_suite(ctx, "fixes")
    return {"failed": _suite_result(entry, lines) if entry["exit"] else None}


def review_suite(ctx):
    """The suite's result for the review: a passing run on this commit is reused, otherwise the suite runs."""
    entry = suite_reused(phase_record(ctx).get("suite", []), ctx.git.head())
    if entry:
        say("suite: reused")
        return _suite_result(entry, [])
    return _suite_result(*_run_suite(ctx, "review"))


def suite_on_edits(ctx):
    """Run build.json's suite on the uncommitted edits, never reusing a pass: the failed result, else None."""
    entry, lines = _run_suite(ctx, "edits")
    return _suite_result(entry, lines) if entry["exit"] else None


def _run_suite(ctx, when):
    """Run build.json's suite from the repository root and record it: (its entry, the last 60 lines of its output)."""
    label = feed_label("suite")
    print(f"{label} $ {ctx.settings['suite']}", file=sys.stderr, flush=True)
    started, begun = utc(ctx.clock.now()), ctx.clock.monotonic()
    proc, lines = ctx.runner.spawn(["sh", "-c", ctx.settings["suite"]], ctx.top, None, None), []
    for line in (x.rstrip("\r\n") for x in proc.lines(60.0) if x is not None):
        print(f"{label} {line}", file=sys.stderr, flush=True)
        lines = [*lines[-59:], line]
    code = proc.wait()
    print(f"{label} exit {code}", file=sys.stderr, flush=True)
    entry = {"started": started, "seconds": round(ctx.clock.monotonic() - begun), "exit": code,
             "head": "" if when == "edits" else ctx.git.head(), "when": when}  # edits are no commit
    path = os.path.join(ctx.pdir, "phase.json")
    doc = load_json(path)
    save_json(path, {**doc, "record": {**doc["record"], "suite": [*doc["record"].get("suite", []), entry]}})
    say("suite: " + ("passed" if not code else f"failed, exit {code}"))
    mark_left(ctx)  # what the suite wrote is no edit of the user's
    return entry, lines


def _suite_result(entry, lines):
    if not entry["exit"]:
        return f"Suite: passed in {entry['seconds']}s"
    return "\n".join([f"Suite: failed, exit {entry['exit']}; the end of its output:", "", "```", *lines, "```"])
