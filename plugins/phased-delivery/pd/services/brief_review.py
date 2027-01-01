import json
import os
from collections import Counter

from pd.data.files import load_json, save_json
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
    {id, text, reason} rows of open items, reason None for an unanswered one; needs_prepare too is empty once a prepare
    revise followed the review. The phase's briefs are reviewed once; a later call reads the recorded review. Writes
    the settled items to phase.json."""
    from pd.services.plan_sessions import read_planning  # not at the top: plan_sessions imports run_phase
    phase = phase_number(ctx)
    runs = read_planning(ctx.plan_dir)["runs"]
    index = last_run(runs, LAYER, phase, True)
    if index < 0:
        review, handed_on = _review(ctx, phase), False
    else:
        review = runs[index]
        later = [x for x in phase_record(ctx).get("runs", []) if (x.get("started") or "") >= review["ended"]]
        handed_on = prepared(later)
    answered = {a["text"]: a for a in review.get("open_item_answers", [])}
    needed, deferred = _settle(os.path.join(ctx.pdir, "phase.json"), answered)
    return {"findings": [] if handed_on else review["findings"], "needs_prepare": [] if handed_on else needed,
            "deferred": deferred}


def _review(ctx, phase):
    items = _open_items(load_json(os.path.join(ctx.pdir, "phase.json"))["brief"])
    res = _call(ctx, {"layer": LAYER, "phase": phase, "inputs": _inputs(ctx, phase, items)})
    if res["result"] != "accepted":
        why = rejected_paths(res["outside"], res["denied"])
        raise Halt("build-error", f"the {LAYER} call ended {res['result']}{why}; see {res['folder']}").at("prepare", None)
    from pd.services.plan_revise import amend_run  # not at the top: plan_revise imports run_phase
    review = {"findings": res["output"]["brief_findings"],
              "open_item_answers": _answered(items, res["output"]["open_item_answers"])}
    amend_run(ctx.plan_dir, review)
    return review


def _open_items(brief):
    assumed = [a["text"] for a in brief["assumptions"] if a["status"] == "open"]
    noted = [n for n in brief["notes"] if "at build:" in n]
    return [*_with_ids("A", assumed), *_with_ids("N", noted)]


def _with_ids(letter, texts):
    return [{"id": f"{letter}{n}", "text": text} for n, text in enumerate(texts, 1)]


def _answered(items, rows):
    """A row counts only when its id is listed and no other row has it."""
    listed = {x["id"]: x["text"] for x in items}
    counts = Counter(r["id"] for r in rows)
    return [{"id": r["id"], "text": listed[r["id"]], "verdict": r["verdict"], "reason": r["reason"]}
            for r in rows if r["id"] in listed and counts[r["id"]] == 1]


def _settle(path, answered):
    """Writes the items answered settled to phase.json at path; returns the (needs_prepare, deferred) rows of the
    others."""
    doc = load_json(path)
    brief = doc["brief"]
    rows = [(item, answered.get(item["text"], {})) for item in _open_items(brief)]
    settled = {item["text"]: a["reason"] for item, a in rows if a.get("verdict") == "settled"}
    if settled:
        assumed = [_verified(a, settled) for a in brief["assumptions"]]
        noted = [_unmarked(n, settled) for n in brief["notes"]]
        save_json(path, {**doc, "brief": {**brief, "assumptions": assumed, "notes": noted}})
    needed = [{**item, "reason": a.get("reason")} for item, a in rows if a.get("verdict") not in ("settled", "later")]
    return needed, [{**item, "reason": a["reason"]} for item, a in rows if a.get("verdict") == "later"]


def _verified(assumption, settled):
    if assumption["status"] != "open" or assumption["text"] not in settled:
        return assumption
    return {**assumption, "status": "verified", "evidence": f"brief review: {settled[assumption['text']]}"}


def _unmarked(note, settled):
    if "at build:" not in note or note not in settled:
        return note
    return f"{note} (brief review: {settled[note]})".replace("at build:", "settled:")


def _call(ctx, ask):
    role = LAYER_ROLES[LAYER]
    pair = route(ctx, role, {}, {"work": f"{ask['phase']}:{LAYER}", "up": 0})
    say(f"{LAYER} {ask['phase']}: role {role}, up 0, {pair['name']}: {pair['why']}")
    res = planner_call(ctx, ask, pair)
    while res["result"] == "moved":
        pair = reroute(ctx, res["label"], pair, res["refusal"])
        res = planner_call(ctx, ask, pair)
    return res


def _inputs(ctx, phase, items):
    plan = load_json(os.path.join(ctx.plan_dir, "plan.json"))
    files = ", ".join(f"`{os.path.join(ctx.pdir, sid)}.json`" for sid in read_stages(ctx))
    opened = [f"- Open items: {json.dumps(items)}"] if items else []
    return [f"- Layer: {LAYER}", f"- Phase: {phase}", f"- Plan folder: `{ctx.plan_dir}`", slice_line(plan, phase),
            f"- Stage files: {files}", *opened, *conventions_line(ctx.top)]
