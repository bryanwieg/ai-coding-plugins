import os

from pd.data.files import load_json
from pd.render.inputs import slice_line
from pd.rules.driver import prepared
from pd.rules.plan_entries import last_run, rejected_paths
from pd.services.calls import reroute, route
from pd.services.inputs import conventions_line
from pd.services.planner_call import LAYER_ROLES, planner_call
from pd.services.run_context import Halt, phase_number, phase_record, read_stages, say

LAYER = "brief-review"


def review_briefs(ctx, action) -> dict:
    """{findings, needs_prepare, deferred}. findings are those no prepare revise has had yet. The other two hold
    {id, text, reason} rows of open items, reason None for an unanswered one. The phase's briefs are reviewed once; a
    later call reads the recorded review."""
    from pd.services.plan_sessions import read_planning  # not at the top: plan_sessions imports run_phase
    phase = phase_number(ctx)
    runs = read_planning(ctx.plan_dir)["runs"]
    index = last_run(runs, LAYER, phase, True)
    if index < 0:
        findings = _review(ctx, phase)
    else:
        review = runs[index]
        later = [x for x in phase_record(ctx).get("runs", []) if (x.get("started") or "") >= review["ended"]]
        findings = [] if prepared(later) else review["findings"]
    return {"findings": findings, "needs_prepare": [], "deferred": []}


def _review(ctx, phase):
    res = _call(ctx, {"layer": LAYER, "phase": phase, "inputs": _inputs(ctx, phase)})
    if res["result"] != "accepted":
        why = rejected_paths(res["outside"], res["denied"])
        raise Halt("build-error", f"the {LAYER} call ended {res['result']}{why}; see {res['folder']}").at("prepare", None)
    from pd.services.plan_revise import amend_run  # not at the top: plan_revise imports run_phase
    findings = res["output"]["brief_findings"]
    amend_run(ctx.plan_dir, {"findings": findings, "open_item_answers": []})
    return findings


def _call(ctx, ask):
    role = LAYER_ROLES[LAYER]
    pair = route(ctx, role, {}, {"work": f"{ask['phase']}:{LAYER}", "up": 0})
    say(f"{LAYER} {ask['phase']}: role {role}, up 0, {pair['name']}: {pair['why']}")
    res = planner_call(ctx, ask, pair)
    while res["result"] == "moved":
        pair = reroute(ctx, res["label"], pair, res["refusal"])
        res = planner_call(ctx, ask, pair)
    return res


def _inputs(ctx, phase):
    plan = load_json(os.path.join(ctx.plan_dir, "plan.json"))
    files = ", ".join(f"`{os.path.join(ctx.pdir, sid)}.json`" for sid in read_stages(ctx))
    return [f"- Layer: {LAYER}", f"- Phase: {phase}", f"- Plan folder: `{ctx.plan_dir}`", slice_line(plan, phase),
            f"- Stage files: {files}", *conventions_line(ctx.top)]
