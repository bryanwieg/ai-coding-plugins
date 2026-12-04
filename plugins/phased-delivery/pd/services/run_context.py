"""The context the driver's steps share: the run's folders, effects and services, its halts and its restore."""

import os
import sys
import time
from types import SimpleNamespace

from pd.data.files import load_json
from pd.effects.legacy import Legacy
from pd.effects.models import Models
from pd.effects.system import Git
from pd.rules.gate import scope
from pd.services.gate import Gate, Refused
from pd.services.models import Routing


class Halt(Exception):
    """A halt of the run: reason (a key of the halts' next texts), its detail, and the step and stage it stopped at
    when known."""

    def __init__(self, reason: str, detail: str, step: str | None = None, stage: str | None = None):
        super().__init__(f"{reason}: {detail}")
        self.reason = reason
        self.detail = detail
        self.step = step
        self.stage = stage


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
    return SimpleNamespace(
        args=args, plan_dir=plan_dir, pdir=pdir, top=top, work=work, settings=args.build,
        instructions=f"- Project instructions: {named}", runner=runner, clock=clock, git=git,
        gate=Gate(top, pdir, git, runner, measurer), models=Models(runner, clock, top),
        routing=Routing(plan_dir, pdir, args.table, args.allow_fable, work), legacy=Legacy(runner))


def say(text: str) -> None:
    print(f"[driver] {text}", file=sys.stderr, flush=True)


def phase_record(ctx) -> dict:
    """The record of phase.json, as it is now."""
    return load_json(os.path.join(ctx.pdir, "phase.json"))["record"]


def gated(ctx, what: str, fn, *args):
    """fn(*args); its errors become halts as build-check.py's exits did: brief-changed for a refusal with exit 5,
    build-error naming what for any other."""
    try:
        return fn(*args)
    except (OSError, ValueError, RuntimeError) as e:  # Refused and Declined are ValueErrors
        if isinstance(e, Refused) and e.code == 5:
            raise Halt("brief-changed", str(e).strip()) from e
        raise Halt("build-error", f"{what}: {last_line(str(e))}") from e


def restore(ctx, paths: list[str] | None = None) -> None:
    """Put paths back as HEAD has them; None: every changed path but the plan's, the caches and the preexisting
    ones."""
    if paths is None:
        kept = {"files": [{"path": p} for p in phase_record(ctx).get("preexisting", [])]}
        paths = scope(ctx.git.changed_paths(), kept, False, False, plan_rel(ctx))[0]
    for p in paths:
        at_head = ctx.runner.run(["git", "-C", ctx.top, "cat-file", "-e", f"HEAD:{p}"], ctx.top).code == 0
        if at_head:
            ctx.git._git("restore", "--source=HEAD", "--staged", "--worktree", "--", p)
            continue
        ctx.git._git("rm", "-q", "--cached", "--ignore-unmatch", "--", p)
        if os.path.lexists(os.path.join(ctx.top, p)):
            os.remove(os.path.join(ctx.top, p))


def plan_rel(ctx) -> str:
    """The plan folder relative to the repository."""
    return os.path.relpath(ctx.plan_dir, ctx.top)


def last_line(text: str) -> str:
    """The last non-blank line of text, trimmed; empty when there is none."""
    lines = [x for x in text.splitlines() if x.strip()]
    return lines[-1].strip() if lines else ""
