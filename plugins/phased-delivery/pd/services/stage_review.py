from pd.measure.similar import similar_functions
from pd.render.inputs import nested, review_lines
from pd.rules.gate import scope
from pd.rules.stage_review import answer_problems, review_items
from pd.services.calls import call, keep_handoff, record_charged, route
from pd.services.run_context import Halt, changed, phase_number, plan_rel, read_stages, say


def review_stage(ctx, action) -> dict:
    """{verdict: commit or build, run}. While run["saved"] holds the action's stage, which lasts from its revision to its
    commit, the caller sends op restore instead of a second revise."""
    if action.args["op"] == "review":
        _review(ctx, action.stage)
    return {"verdict": "commit", "run": action.args["run"]}


def _review(ctx, sid):
    items, extra = _inputs(ctx, sid)
    res = _call(ctx, sid, extra, route(ctx, "pass", {}, {"work": f"{phase_number(ctx)}:{sid}:review"}))
    problems = _problems(res, items)
    if not problems:
        return
    say(f"stage-review-{sid}: invalid report; again, told its problems")
    ran = res["pair"]
    again = _call(ctx, sid, [*extra, *nested("The last report's problems", problems, str)],
                  route(ctx, **ran["asked"], held=ran["tool"]))
    left = _problems(again, items)
    if left:
        raise Halt("review-invalid", "; ".join(left))


def _inputs(ctx, sid):
    """(the items to answer, the call's extra)."""
    paths = scope(changed(ctx), {"files": []}, False, [], plan_rel(ctx))[0]
    pairs, not_compared = similar_functions(ctx.top, "HEAD", paths)
    items = review_items(read_stages(ctx)[sid]["brief"], pairs)
    return items, [*review_lines(items),
                   *nested("Changed code paths not compared with existing functions", not_compared, "`{}`".format),
                   "- Uncommitted patch:", ctx.git.patch("HEAD", paths)]


def _call(ctx, sid, extra, pair):
    label = f"stage-review-{sid}"
    ask = {"label": label, "kind": "stage-review", "sid": sid, "extra": extra, "keep_briefs": False,
           "what": "stage-review", "flags": {}}
    res = call(ctx, ask, pair)
    record_charged(ctx, ask["what"], res["pair"], res, ask["flags"])
    if res["exit"] == 8:
        raise Halt("review-capped", f"the {label} call reached its cost cap")
    if res["exit"]:
        raise Halt("build-error", res["stderr"])
    if not res["protected"]:
        keep_handoff(ctx, res)
    return res


def _problems(res, items):
    """Why an exit-0 call's review does not stand; empty when it does."""
    if res["protected"]:
        return [f"the call changed {', '.join(res['protected'])}: a review may change nothing"]
    similar = [i["id"] for i in items if i["kind"] == "similar"]
    others = [i["id"] for i in items if i["kind"] != "similar"]
    report = res["report"]
    return [*(f"`similar`: {p}" for p in answer_problems(report["similar"], similar)),
            *(f"`items`: {p}" for p in answer_problems(report["items"], others))]
