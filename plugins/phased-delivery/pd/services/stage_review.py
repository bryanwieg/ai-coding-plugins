import os
from typing import NamedTuple

from pd.data.files import load_json, save_json
from pd.data.records import settle_stage
from pd.effects.baseline import Baseline
from pd.measure.similar import similar_functions
from pd.render.inputs import nested, prompt_inputs, review_lines
from pd.rules.driver import stop_why
from pd.rules.gate import scope
from pd.rules.pushback import pick_name
from pd.rules.review import describe
from pd.rules.routing import TOP_UP_USD
from pd.rules.stage_review import answer_problems, open_rows, outside_brief, repair_step, review_items, review_step
from pd.services.calls import call, fork_ask, keep_handoff, record_charged, route, stage_pair
from pd.services.carried import recheck
from pd.services.inputs import call_inputs
from pd.services.run_context import (Halt, changed, gated, guarded, mark_left, phase_number, phase_record, plan_check,
                                     plan_doc, plan_rel, read_stages, restore, say)

# in the detail of call's halt for a reviser's edits, by then put back: its reason is that of a failed call too
BARRED_EDITS = "changed files it may not"
REPORT_NOW = ("- Report now: the review reached its spending limit. Give the report now, with every listed ID answered, "
              "and run nothing more.")


class Version(NamedTuple):
    """A stage as its gate last passed it."""
    baseline: Baseline
    brief: dict
    build: dict  # the accepted attempt
    rows: list[dict]  # its open findings, as the stage record keeps them


def review_stage(ctx, action) -> dict:
    """{verdict: commit or build, run}. While run["saved"] holds the action's stage, which lasts from its revision to its
    commit, the caller sends op restore instead of a second revise."""
    sid, run = action.stage, action.args["run"]
    saved = dict(run.get("saved", {}))
    try:
        verdict = _settle(ctx, sid, saved) if action.args["op"] == "review" else _fall_back(ctx, sid, saved[sid])
    except BaseException:  # an interrupted review too would leave its build's pair used up
        _abandon(ctx, sid, saved)
        raise
    if verdict == "commit":
        saved.pop(sid).baseline.close()
    return {"verdict": verdict, "run": {**run, "saved": saved}}


def _abandon(ctx, sid, saved):
    """A failed reject is only said, so that the halt that ended the review is the one raised."""
    if sid in saved:
        saved[sid].baseline.close()
    try:
        gated("reject", _reject, ctx, sid, "its stage review halted")
    except Halt as h:
        say(f"stage {sid}: its accepted build is not rejected: {h}")


def _reject(ctx, sid, why):
    for _ in _accepted(read_stages(ctx)[sid]):
        ctx.gate.reject(sid, why)


def _settle(ctx, sid, saved):
    """The verdict on the accepted build, which replaces the stage's version in saved."""
    revised = sid in saved
    disputed = [r for r in saved[sid].rows if r["disposition"] == "disputed"] if revised else []
    _save_version(ctx, sid, saved)
    brief = saved[sid].brief
    report = _review(ctx, sid)["report"]
    found = {f"{sid}:r{brief['revision']}:{i}": f for i, f in enumerate(report["findings"])}
    step, ids = review_step(found, [f["path"] for f in brief["files"]], revised)
    if step == "question":
        raise Halt("question", "\n".join(f"{i}: {describe(found[i], 'open')}" for i in ids))
    asked = {i: found[i] for i in ids}
    answers, passed = _repair(ctx, sid, asked) if step == "repair" else ([], False)
    if step == "repair":
        mark_left(ctx)  # what its checks wrote is no edit of the user's
        step = repair_step(answers, passed, revised)
    if passed and step != "commit":
        _save_version(ctx, sid, saved)
    saved[sid] = saved[sid]._replace(rows=disputed + open_rows(asked, answers, passed))
    if step == "commit":
        _store(ctx, sid, saved[sid].rows, None)
        return "commit"
    if step == "revise" and _revised(ctx, sid, saved):
        return "build"
    return _fall_back(ctx, sid, saved[sid])


def _save_version(ctx, sid, saved):
    stage = read_stages(ctx)[sid]
    version = Version(guarded(Baseline, ctx.git, ctx.plan_dir, [ctx.work]), stage["brief"], _accepted(stage)[-1], [])
    if sid in saved:
        saved[sid].baseline.close()
    saved[sid] = version


def _store(ctx, sid, rows, brief):
    path = os.path.join(ctx.pdir, f"{sid}.json")
    save_json(path, settle_stage(load_json(path), rows, brief))


def _revised(ctx, sid, saved):
    """Whether the stage's one revision can be built; if not, what it changed of the plan is put back. Either way
    the stage's code is left at HEAD."""
    gated("reject", _reject, ctx, sid, "its stage review findings need a revision")
    restore(ctx)  # the plan check refuses a brief that creates a file already in the tree
    mark_left(ctx)
    own = f"{os.path.basename(ctx.pdir)}/{sid}.json"
    listed = "\n".join(map(_row_line, saved[sid].rows))
    before = gated("plan files", _plan_files, ctx)
    res = _revise_call(ctx, sid, listed)
    after = gated("plan files", _plan_files, ctx)
    report = (res and res["report"]) or {}
    outside = outside_brief(before, after, own)
    edited = after[own].get("brief") != before[own]["brief"]
    usable = report.get("result") == "revised" and edited and not outside and not plan_check(ctx)
    if not usable:  # before the run is recorded: the gate records nothing in a plan that fails its checks
        _put_back(ctx, saved[sid].baseline, [*outside, own])
    if res:
        _log(ctx, "revise", res)
        keep_handoff(ctx, res, not usable)
    if report.get("result") == "escalate" and report.get("open_choice"):
        raise Halt("question", f"{(report['reason'] or {}).get('why')}\n{listed}")
    tried = "; the brief's one revision did not settle it"
    saved[sid] = saved[sid]._replace(rows=[{**r, "tried": r["tried"] + tried} for r in saved[sid].rows])
    return usable


def _row_line(row):
    f = row["finding"]
    return (f"{row['id']}: {describe(f, row['disposition'])}; fix_paths: {', '.join(f['fix_paths']) or 'none'}; "
            f"tried: {row['tried']}")


def _plan_files(ctx):
    """{plan-relative path: parsed JSON or text}, the call folders left out."""
    skipped = (os.path.join(ctx.plan_dir, "runs"), ctx.work)
    paths = []
    for root, folders, names in os.walk(ctx.plan_dir):
        folders[:] = [d for d in folders if os.path.join(root, d) not in skipped]
        paths += [os.path.join(root, n) for n in names]
    return {os.path.relpath(p, ctx.plan_dir): plan_doc(p) or _text(p) for p in paths}


def _text(path):
    with open(path, errors="replace") as f:
        return f.read()


def _revise_call(ctx, sid, listed):
    """call's answer, not yet recorded; None when it halted for edits the reviser may not make."""
    ask = {"label": "revise", "kind": "revise", "sid": sid, "extra": [f"- Problem: stage-review: stage {sid}\n{listed}"],
           "keep_briefs": False, "what": "revise", "flags": {}}
    pair = route(ctx, "revise", {}, {"work": f"{phase_number(ctx)}:{sid}"})
    try:
        return call(ctx, ask, pair)
    except Halt as h:
        if h.reason != "record-changed" and BARRED_EDITS not in h.detail:
            raise
        say(f"stage {sid}: revision refused: {h.detail}")
        return None


def _put_back(ctx, baseline, paths):
    """Plan-relative paths as baseline has them, but for the records written since."""
    full = [os.path.join(ctx.plan_dir, p) for p in paths]
    docs = {p: plan_doc(p) or {} for p in full}
    guarded(baseline.restore, [os.path.relpath(p, ctx.top) for p in full])
    for path, doc in docs.items():
        if "record" in doc and os.path.exists(path):
            save_json(path, {**load_json(path), "record": doc["record"]})


def _fall_back(ctx, sid, version):
    """commit, once the gate accepts the restored version; with no model call."""
    users = {"files": [{"path": p} for p in phase_record(ctx)["preexisting"]]}
    guarded(version.baseline.restore, scope(guarded(version.baseline.changed), users, False, [], plan_rel(ctx))[0])
    _store(ctx, sid, version.rows, version.brief)
    build = version.build
    say(f"stage {sid}: back to the version that last passed its gate")
    logged = recheck(ctx, sid, build, fix=build["fix"])
    if logged["result"] != "accepted":
        raise Halt("build-error", f"the saved version of stage {sid}, built at revision {build['revision']} by "
                                  f"{pick_name(build)}, failed its gate again: {logged['why']}")
    return "commit"


def _review(ctx, sid):
    """The call whose report stands."""
    items, extra = _inputs(ctx, sid)
    res = _call(ctx, sid, extra, route(ctx, "pass", {}, {"work": f"{phase_number(ctx)}:{sid}:review"}))
    problems = _problems(res, items)
    if not problems:
        return res
    say(f"stage-review-{sid}: invalid report; again, told its problems")
    ran = res["pair"]
    again = _call(ctx, sid, [*extra, *nested("The last report's problems", problems, str)],
                  route(ctx, **ran["asked"], held=ran["tool"]))
    left = _problems(again, items)
    if left:
        raise Halt("review-invalid", "; ".join(left))
    return again


def _inputs(ctx, sid):
    """(the items to answer, the call's extra)."""
    paths = scope(changed(ctx), {"files": []}, False, [], plan_rel(ctx))[0]
    pairs, not_compared = similar_functions(ctx.top, "HEAD", paths)
    items = review_items(read_stages(ctx)[sid]["brief"], pairs)
    return items, [f"- Test folder: `{os.path.join(os.path.abspath(ctx.work), f'scratch-{sid}')}`",
                   *review_lines(items),
                   *nested("Changed code paths not compared with existing functions", not_compared, "`{}`".format),
                   "- Uncommitted patch:", ctx.git.patch("HEAD", paths)]


def _call(ctx, sid, extra, pair):
    ask = {"label": f"stage-review-{sid}", "kind": "stage-review", "sid": sid, "extra": extra, "keep_briefs": False,
           "what": "stage-review", "flags": {}, "session": {"mode": "new"}}
    first = call(ctx, ask, pair)
    _log(ctx, ask["what"], first)
    res = _top_up(ctx, ask, first) if first["exit"] == 8 else first
    if not res["protected"]:
        keep_handoff(ctx, res)
    return res


def _top_up(ctx, ask, capped):
    """The answer of the capped call's session, resumed once; protected holds the paths of both calls."""
    say(f"{ask['label']}: reached its cost cap; resumed once for its report")
    request = {"items": [{"text": REPORT_NOW}], "handoffs": [], "reference": []}
    again = {**ask, "extra": [], "prepared": request, "moved_extra": ask["extra"],
             "session": {"mode": "resume", "after": capped["folder"]}}
    res = call(ctx, again, {**capped["pair"], "cap_usd": TOP_UP_USD})
    _log(ctx, again["what"], res)
    if res["exit"] == 8:
        raise Halt("review-capped", f"the {ask['label']} call reached its cost cap, and so did its top-up")
    return {**res, "protected": list(dict.fromkeys([*capped["protected"], *res["protected"]]))}


def _log(ctx, what, res):
    """Record the run; Halt build-error unless it exited 0 or, at its cost cap, 8."""
    record_charged(ctx, what, res["pair"], res, {})
    if res["exit"] not in (0, 8):
        raise Halt("build-error", res["stderr"])


def _problems(res, items):
    """Why an exit-0 call's review does not stand; empty when it does."""
    if res["protected"]:
        return [f"the call changed {', '.join(res['protected'])}: a review may change nothing"]
    similar = [i["id"] for i in items if i["kind"] == "similar"]
    others = [i["id"] for i in items if i["kind"] != "similar"]
    report = res["report"]
    return [*(f"`similar`: {p}" for p in answer_problems(report["similar"], similar)),
            *(f"`items`: {p}" for p in answer_problems(report["items"], others))]


def _repair(ctx, sid: str, found: dict[str, dict]) -> tuple[list[dict], bool]:
    """(the answers, none unless every finding of found, {id: finding}, has one; whether the repair passed). A repair
    that did not pass leaves its changes in the tree."""
    extra = review_lines([{**f, "id": i} for i, f in found.items()])
    prepared = call_inputs(ctx, sid, "stage-repair", extra)
    stage = read_stages(ctx)[sid]
    pair = stage_pair(ctx, sid, stage, prompt_inputs(prepared, "stage-repair", sid)[0], _build_pin(stage),
                      list(found.values()))
    flags = {"fix": _accepted(stage)[-1]["fix"], "role": "fixer", "origin": "stage-repair"}
    ask = {"label": f"stage-repair-{sid}", "kind": "stage-repair", "sid": sid, "extra": extra, "keep_briefs": True,
           "what": sid, "flags": flags, "prepared": prepared, **fork_ask(ctx, sid, pair)}
    res = call(ctx, ask, pair)
    result = record_charged(ctx, sid, res["pair"], res, flags)["result"]
    if result == "error":
        raise Halt("build-error", res["stderr"])
    answers, why = _answered(res, list(found))
    if why and result == "accepted":
        gated("reject", ctx.gate.reject, sid, why)
        say(f"stage {sid}: repair rejected after its checks passed: {why}")
    passed = result == "accepted" and not why
    keep_handoff(ctx, res, not passed)
    return answers, passed


def _build_pin(stage):
    """The route steps that hold a call at the pick of the stage's accepted, uncommitted build."""
    return {"up": 0, "pinned": _accepted(stage)[-1]["routed"]["name"], "pin_from": "session"}


def _accepted(stage):
    """The accepted, uncommitted attempts."""
    return [x for x in stage["record"]["attempts"] if x["result"] == "accepted" and not x["commit"]]


def _answered(res, ids):
    """(the report's answers, none when an id lacks its one answer; why the repair does not stand, or '')."""
    report = res["report"] or {}
    answers = report.get("finding_answers", [])
    problems = answer_problems(answers, ids)
    edited = f"edited {', '.join(res['protected'])}" if res["edited"] else ""
    return [] if problems else answers, stop_why(report) or edited or "; ".join(problems)
