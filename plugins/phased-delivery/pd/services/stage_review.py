from pd.measure.similar import similar_functions
from pd.render.inputs import nested, prompt_inputs, review_lines
from pd.rules.driver import stop_why
from pd.rules.gate import scope
from pd.rules.pushback import pick_name
from pd.rules.stage_review import answer_problems, review_items
from pd.services.calls import call, fork_ask, keep_handoff, record_charged, route, stage_pair
from pd.services.inputs import call_inputs
from pd.services.run_context import Halt, changed, gated, phase_number, plan_rel, read_stages, say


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


def _repair(ctx, sid: str, found: dict[str, dict]) -> tuple[list[dict], bool]:
    """(the answers, none unless every finding of found, {id: finding}, has one; whether the repair passed). A repair
    that did not pass leaves its changes in the tree."""
    extra = review_lines([{**f, "id": i} for i, f in found.items()])
    prepared = call_inputs(ctx, sid, "stage-repair", extra)
    stage = read_stages(ctx)[sid]
    pair = stage_pair(ctx, sid, stage, prompt_inputs(prepared, "stage-repair", sid)[0], _build_pin(stage),
                      list(found.values()))
    flags = {"fix": False, "role": "fixer", "origin": "stage-repair"}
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
    build = next(x for x in reversed(stage["record"]["attempts"]) if x["result"] == "accepted" and not x["commit"])
    return {"up": 0, "pinned": pick_name(build), "pin_from": "session"}


def _answered(res, ids):
    """(the report's answers, none when an id lacks its one answer; why the repair does not stand, or '')."""
    report = res["report"] or {}
    answers = report.get("finding_answers", [])
    problems = answer_problems(answers, ids)
    edited = f"edited {', '.join(res['protected'])}" if res["edited"] else ""
    return [] if problems else answers, stop_why(report) or edited or "; ".join(problems)
