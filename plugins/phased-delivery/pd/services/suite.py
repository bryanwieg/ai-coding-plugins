from pd.rules.gate import scope
from pd.rules.review import suite_reused
from pd.services.run_context import Halt, changed, phase_record, plan_rel, run_suite, say, suite_result

_WHEN = {"start": "start", "rebuild": "edits"}  # suite_step's step: the `when` of its record.suite entry


def suite_step(ctx, action) -> dict:
    """{failed: the failure text, or None}; the caller rejects the build for a failure at step `rebuild` only. Raises
    Halt suite-slow."""
    return {"failed": _failure(ctx, _WHEN[action.args["step"]])}


def pending_suite(ctx) -> str | None:
    """The failure text of the suite on the uncommitted edits; None when it passes or none is set. Raises Halt
    suite-slow."""
    return _failure(ctx, "edits") if ctx.settings["suite"] else None


def review_suite(ctx) -> str:
    """A passing run on this commit is reused. Raises Halt suite-slow."""
    entry = _passed_on_head(ctx)
    if entry:
        say("suite: reused")
        return suite_result(entry, [])
    return suite_result(*_run_in_limit(ctx, "review"))


def suite_after_fixes(ctx, _args) -> dict:
    """{failed: the failure text, or None}; a passing run on HEAD is reused. Raises Halt suite-slow."""
    if _passed_on_head(ctx):
        return {"failed": None}
    say("suite: after fixes")
    return {"failed": _failure(ctx, "fixes")}


def _passed_on_head(ctx):
    return suite_reused(phase_record(ctx).get("suite", []), ctx.git.head())


def _failure(ctx, when):
    entry, lines = _run_in_limit(ctx, when)
    return suite_result(entry, lines) if entry["exit"] else None


def _run_in_limit(ctx, when):
    entry, lines = run_suite(ctx, when)
    if entry.get("timed_out"):
        pending = scope(changed(ctx), {"files": []}, False, [], plan_rel(ctx))[0]
        halt = Halt("suite-slow", f"the suite was stopped at its time limit, after {entry['seconds']}s; uncommitted "
                                  f"pending edits, left in the tree: {', '.join(pending) or 'none'}")
        halt.final = True
        raise halt
    return entry, lines
