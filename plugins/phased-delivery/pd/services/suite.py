import os

from pd.effects.baseline import Baseline
from pd.rules.gate import scope
from pd.rules.review import suite_reused
from pd.services.run_context import (Halt, changed, gated, guarded, mark_left, phase_record, plan_rel, read_stages,
                                     restore, run_suite as run_limited_suite, say, suite_result)
from pd.services.speed_suite import speed_up

_WHEN = {"start": "start", "rebuild": "edits"}


def suite_step(ctx, action) -> dict:
    """The caller handles ordinary failures. On a suite-slow halt, reject a rebuild before propagating the halt."""
    step = action.args["step"]
    try:
        return {"failed": _failure(ctx, _WHEN[step])}
    except Halt as h:
        if step == "rebuild":
            _reject_build(ctx, action, str(h))
        raise


def pending_suite(ctx) -> str | None:
    """Return failure text or None for a pass or unset suite. An unsuccessful speed-up raises Halt."""
    return _failure(ctx, "edits") if ctx.settings["suite"] else None


def review_suite(ctx) -> str:
    """An unsuccessful speed-up raises Halt."""
    entry = _passed_on_head(ctx)
    if entry:
        say("suite: reused")
        return suite_result(entry, [])
    return suite_result(*_run_in_limit(ctx, "review"))


def suite_after_fixes(ctx, _args) -> dict:
    """An unsuccessful speed-up raises Halt."""
    if _passed_on_head(ctx):
        return {"failed": None}
    say("suite: after fixes")
    return {"failed": _failure(ctx, "fixes")}


def _reject_build(ctx, action, why):
    """Free the model pairs for a rerun. Log rejection errors to preserve the original halt."""
    try:
        for x in gated("read the stages", read_stages, ctx)[action.stage]["record"]["attempts"]:
            if x["result"] == "accepted" and not x["commit"]:
                gated("reject", ctx.gate.reject, action.stage, why)
    except Halt as h:
        say(f"the accepted build is not rejected: {h}")


def _passed_on_head(ctx):
    return suite_reused(phase_record(ctx).get("suite", []), ctx.git.head())


def _failure(ctx, when):
    entry, lines = _run_in_limit(ctx, when)
    return suite_result(entry, lines) if entry["exit"] else None


def _run_in_limit(ctx, when):
    """On completion within the limit, restore newly changed paths so the next call is not charged for suite writes."""
    before = _pending(ctx)
    entry, lines = run_suite(ctx, when)
    if entry.get("timed_out"):
        accepted = speed_up(ctx)
        if accepted is not None:
            return accepted
        halt = Halt("suite-slow", f"the suite was stopped at its time limit after {entry['seconds']}s. "
                                  "See phase.json's record.speed_ups for the cause of the failed speed-up. "
                                  f"Pending edits left uncommitted: {', '.join(_pending(ctx)) or 'none'}")
        halt.final = True
        raise halt
    written = [p for p in _pending(ctx) if p not in before]
    if written:
        restore(ctx, written)
        mark_left(ctx)
    return entry, lines


def run_suite(ctx, when):
    """Restores the working files and index on timeout and retains the suite record."""
    record = os.path.join(ctx.pdir, "phase.json")
    try:
        baseline = guarded(Baseline, ctx.git, ctx.plan_dir, [ctx.work, record])
    except Halt:
        entry, lines = run_limited_suite(ctx, when)
        if entry.get("timed_out"):
            raise
        return entry, lines
    try:
        entry, lines = run_limited_suite(ctx, when)
        if entry.get("timed_out"):
            guarded(baseline.restore)
            mark_left(ctx)
        return entry, lines
    finally:
        baseline.close()


def _pending(ctx):
    return scope(changed(ctx), {"files": []}, False, [], plan_rel(ctx))[0]
