"""The `curate` action of the driver: the curator's call, the check of its edits, then their commit or undo."""

import os

from pd.data.files import load_json, save_json
from pd.measure.prose import code_changes
from pd.rules.driver import stop_why
from pd.rules.gate import scope
from pd.rules.load import DOCS
from pd.services.calls import call, record_charged, route
from pd.services.phase_tests import CONVENTIONS, READ_TOOLS
from pd.services.run_context import Halt, changed, gated, last_line, phase_number, plan_rel, say, suite_on_edits


def curate_step(ctx, action) -> dict:
    """Carries out the driver's `curate` action; raises Halt, its edits then left for the driver to put back."""
    del action
    say("curator: start")
    done = _curated(ctx)
    path = os.path.join(ctx.pdir, "phase.json")
    phase = load_json(path)  # read after the calls and the suite, which add their runs
    save_json(path, {**phase, "record": {**phase["record"], "curator": done}})
    say(f"curator: committed {done['commit']}" if done["commit"] else "curator: no text needed an edit")
    return {}


def _curated(ctx):
    """record.curator of the call, its checked edits committed."""
    res = _called(ctx, "curator", [], {})
    if res["failed"]:
        raise Halt("curate-failed", res["failed"])
    paths = scope(changed(ctx), {"files": []}, False, [], plan_rel(ctx))[0]
    unchecked = _unchecked(ctx, paths, res["protected"])
    suite = _read(ctx, unchecked) if unchecked else None
    if suite == "passed":  # the suite may have rewritten a file the script had checked
        _unchecked(ctx, paths, [])
    return {"commit": _commit(ctx, paths, res["pair"]) if paths else None,
            "folder": os.path.relpath(res["folder"], ctx.plan_dir), "files": paths,
            "by_script": [p for p in paths if p not in unchecked and not p.endswith(DOCS)], "by_reader": unchecked,
            "suite": suite, "approvals": res["report"]["approvals"], "suggestions": res["report"]["suggestions"]}


def _called(ctx, kind, paths, limits):
    """The charged call of kind, its pair narrowed by limits, with `failed`: why it failed or stopped, else None;
    `failed` alone when the call raised an error."""
    pair = {**route(ctx, kind, {}, {"work": phase_number(ctx)}), **limits}
    ask = {"label": kind, "kind": kind, "sid": None, "extra": paths, "keep_briefs": False, "what": kind, "flags": {}}
    try:
        res = call(ctx, ask, pair)
    except (OSError, ValueError, RuntimeError) as e:
        return {"failed": f"the {kind} call failed: {last_line(str(e))}"}
    record_charged(ctx, kind, res["pair"], res, {})
    failed = f"the {kind} call failed, exit {res['exit']}: {res['stderr']}" if res["exit"] else stop_why(res["report"])
    return {**res, "failed": failed}


def _unchecked(ctx, paths, protected):
    """The paths the script does not check for their language; a Halt names each path changed as no curator may."""
    present = [p for p in paths if os.path.lexists(os.path.join(ctx.top, p))]
    code, unchecked = code_changes(ctx.top, "HEAD", present)
    faults = {"code changed": code, "deleted": [p for p in paths if p not in present],
              "not the curator's to change": [*protected, *(p for p in paths if p == CONVENTIONS)]}
    refused = [f"{fault}: {', '.join(found)}" for fault, found in faults.items() if found]
    if refused:
        raise Halt("curate-failed", "; ".join(refused))
    return unchecked


def _read(ctx, paths):
    """record.curator.suite once the suite passed and the reader found only text changed in each of paths."""
    suite = ctx.settings["suite"]
    failed = suite_on_edits(ctx) if suite else None
    if failed:
        raise Halt("curate-failed", f"edits to {', '.join(paths)}: {failed}")
    res = _called(ctx, "curator-check", paths, {"tools": READ_TOOLS})
    if res["failed"]:
        raise Halt("curate-failed", f"edits to {', '.join(paths)}: {res['failed']}")
    checked = res["report"]["checked"]
    refused = [p for p in paths if {x["verdict"] for x in checked if x["path"] == p} != {"text-only"}]
    if refused:
        raise Halt("curate-failed", f"not found text-only by the curator-check call: {', '.join(refused)}; see "
                                    f"{res['folder']}/report.md")
    return "passed" if suite else "none"


def _commit(ctx, paths, pair):
    trailers = [f"Phase: {os.path.relpath(ctx.pdir, ctx.top)}", f"Model: {pair['model']}", f"Effort: {pair['effort']}",
                *ctx.settings["trailers"]]
    subject = f"{os.path.basename(ctx.pdir)} curator"
    return gated("commit the curator's edits", ctx.git.commit, paths, "\n".join([subject, "", *trailers]))
