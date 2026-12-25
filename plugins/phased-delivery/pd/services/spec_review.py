import json
import os
from pathlib import Path

from pd.data.files import save_json
from pd.rules.gate import TRIES
from pd.rules.spec_review import items_to_judge, spec_items, unsettled_detail, verdict_problems
from pd.services.calls import reroute, route
from pd.services.phase_tests import CONVENTIONS
from pd.services.plan_revise import amend_run
from pd.services.plan_sessions import read_planning
from pd.services.planner_call import LAYER_ROLES, planner_call, unless_final
from pd.services.run_context import Halt, gated, say, utc

LAYER = "spec-review"


def reviewed_spec(ctx) -> dict | None:
    """A `last` outcome holding the halt for next_plan_action; None when every item is settled."""
    try:
        _review(ctx)
    except Halt as h:
        return {"halt": {"reason": h.reason, "detail": h.detail}, "layer": LAYER, "phase": None}
    return None


def _review(ctx):
    paths = _rule_paths(ctx)
    text = gated(ctx.args.spec, Path(ctx.args.spec).read_text, "utf-8")
    rules = [gated(path, Path(path).read_text, "utf-8") for path in paths]
    items, faults = spec_items(text, rules)
    if faults:
        raise Halt("spec-format", "\n".join(faults))
    asked, settled = items_to_judge(items, read_planning(ctx.plan_dir).get("spec_review", []))
    kept = [{"id": x["id"], "verdict": "keep", "source": "user_answer", "quote": "", "smaller": "",
             "reason": "the user settled this item"} for x in settled]
    with unless_final(ctx, lambda: _record(ctx, items, kept)):
        verdicts = _verdicts(ctx, _inputs(ctx, paths, asked),
                             lambda answer: verdict_problems(answer, asked, text, rules)) if asked else []
    _record(ctx, items, verdicts)
    detail = unsettled_detail(items, read_planning(ctx.plan_dir)["spec_review"])
    if detail:
        raise Halt("spec-verdicts", detail)


def _rule_paths(ctx):
    conventions = os.path.join(ctx.top, CONVENTIONS)
    listed = [os.path.join(ctx.top, p) for p in ctx.settings.get("instructions", [])]
    return list(dict.fromkeys([*listed, *([conventions] if os.path.exists(conventions) else [])]))


def _inputs(ctx, paths, asked):
    named = ", ".join(f"`{p}`" for p in paths) or "none"
    return [f"- Layer: {LAYER}", f"- Spec: `{ctx.args.spec}`", f"- Rules: {named}", "- Items:",
            *(f"  - {json.dumps(x)}" for x in asked)]


def _verdicts(ctx, inputs, problems_of):
    """The first answer that problems_of finds no fault in; Halt spec-review-failed after TRIES calls."""
    problems = []
    for _ in range(TRIES):
        found = ["- Problems:", *(f"  - {json.dumps(p)}" for p in problems)] if problems else []
        res = _call(ctx, [*inputs, *found])
        problems = _judged(ctx, res, problems_of)
        if not problems:
            return res["output"]["spec_verdicts"]
    raise Halt("spec-review-failed", "\n".join(f"{p['id']}: {p['msg']}" for p in problems))


def _call(ctx, inputs):
    ask, pin = {"layer": LAYER, "inputs": inputs}, ctx.settings.get("review_pair")
    steps = {"work": LAYER, "up": 0, **({"pinned": pin, "pin_from": "build.json"} if pin else {})}
    pair = route(ctx, LAYER_ROLES[LAYER], {}, steps)
    say(f"{LAYER}: role {LAYER_ROLES[LAYER]}, up {steps['up']}, {pair['name']}: {pair['why']}")
    res = planner_call(ctx, ask, pair)
    while res["result"] == "moved":
        pair = reroute(ctx, res["label"], pair, res["refusal"])
        res = planner_call(ctx, ask, pair)
    return res


def _judged(ctx, res, problems_of):
    if res["result"] != "accepted":
        paths = ", ".join(res["outside"]) or "none"
        return [{"id": LAYER, "msg": f"the last try was {res['result']}; paths it changed or may not read: {paths}"}]
    problems = problems_of(res["output"]["spec_verdicts"])
    amend_run(ctx.plan_dir, {"gate": problems, "result": "failed" if problems else "accepted"})
    return problems


def _record(ctx, items, verdicts):
    texts, at = {x["id"]: x["item"] for x in items}, utc(ctx.clock.now())
    doc = read_planning(ctx.plan_dir)
    entries = [*doc.get("spec_review", []), *({**v, "item": texts[v["id"]], "at": at} for v in verdicts)]
    save_json(os.path.join(ctx.plan_dir, "planning.json"), {**doc, "spec_review": entries})
