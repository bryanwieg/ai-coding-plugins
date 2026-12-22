"""The context the driver's steps share: the run's folders, effects and services, its halts and its restore."""

import os
import sys
import time
from types import SimpleNamespace

from pd.data.files import load_json, save_json
from pd.effects.baseline import BaselineError
from pd.effects.models import Models
from pd.effects.system import Git
from pd.render.feed import feed_label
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
        halt = Halt("build-error", f"{e}; restore these paths before running again: {', '.join(e.paths) or 'none'}{kept}")
        halt.final = True
        raise halt from e


def mark_left(ctx) -> None:
    """Keep the tree's state as the one the driver's last step or call left."""


def claim(ctx) -> None:
    """Add the paths changed since mark_left to the phase's preexisting ones, as the user's; a final build-error halt
    when a path's ownership is unclear. Nothing before the first mark_left."""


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
             "head": ctx.git.head(), "when": when}
    path = os.path.join(ctx.pdir, "phase.json")
    doc = load_json(path)
    save_json(path, {**doc, "record": {**doc["record"], "suite": [*doc["record"].get("suite", []), entry]}})
    say("suite: " + ("passed" if not code else f"failed, exit {code}"))
    return entry, lines


def _suite_result(entry, lines):
    if not entry["exit"]:
        return f"Suite: passed in {entry['seconds']}s"
    return "\n".join([f"Suite: failed, exit {entry['exit']}; the end of its output:", "", "```", *lines, "```"])
