import json
import os
import re
from itertools import chain

from pd.data.plan import OPTIONAL
from pd.effects.codex import denied_by
from pd.effects.stream_reads import opened_files
from pd.rules.plan_driver import mark_unlisted
from pd.rules.plan_entries import last_run, review_layer, session_tries
from pd.rules.revise_gate import FITS, first_verdicts, revise_problems
from pd.rules.split import run_tool
from pd.services.calls import route
from pd.services.plan_sessions import changed_keys, changed_since, read_json, read_planning, resumable
from pd.services.planner_call import denied_reads, planner_call
from pd.services.run_context import Halt, plan_rel
from pd.services.run_phase import save_json

AUTHOR = ("- Revise rules: each finding is decided; change the entries so it no longer holds; open the lines it cites "
          "before answering; dispute it only with a path:line that shows it false. Answer each now finding by its id "
          "in finding_answers.")


def plan_docs(ctx) -> dict:
    return {"spec": ctx.args.spec, "design": ctx.args.design}


def amend_run(plan_dir: str, fields: dict) -> None:
    """Adds fields to planning.json's last run, the call just made."""
    doc = read_planning(plan_dir)
    runs = [*doc["runs"][:-1], {**doc["runs"][-1], **fields}]
    save_json(os.path.join(plan_dir, "planning.json"), {**doc, "runs": runs})


def items_call(ctx, call: dict, items: list, after: str) -> tuple[dict | None, dict]:
    """(the items step's result, its pair), or (None, the new pair) when the work moves to another tool, which needs a
    fresh draft."""
    draft, layer, phase = call["pair"], call["layer"], call["phase"]
    amend_run(ctx.plan_dir, {"result": "drafted"})
    asked = draft["asked"]
    steps = {"work": asked["steps"]["work"], "up": 0, "pinned": draft["name"], "pin_from": "session"}
    pair = route(ctx, asked["role"], asked["needs"], steps, held=draft["tool"])
    if pair["tool"] != draft["tool"]:
        return None, pair
    # The router's top role can change picks as the premium cap falls.
    continued = {**draft, "split": pair["split"]}
    lines = [f"- Layer: {layer}", "- Step: items", *_bullets("Items", items)]
    ask = {"layer": layer, "phase": phase, "stage": None, "inputs": lines, "step": "items", "after": after}
    return planner_call(ctx, ask, continued), continued


def call_args(ctx, a: dict) -> dict:
    """A fresh revise's first try gets no resume; its retries continue the failed fresh session. A check resumes when
    its tool has the review session's transcript."""
    if a.get("fresh") and not a.get("retry"):
        return {k: v for k, v in a.items() if k != "resume"}
    if a.get("step") != "check" or not a.get("after"):
        return a
    held = {**a, "resume": {"after": a["after"], "pick": a["pair"], "tool": run_tool(a)}}
    return held if resumable(ctx.plan_dir, ctx.models.config, held) else a


def answer_lines(ctx, a: dict, after: str | None) -> list[str]:
    """after is the resumed session's folder; a check in a new session, None, is also given its answered findings and
    the entries changed since the review."""
    if a.get("step") == "check":
        new = [] if after else [*_bullets("Findings", a["answered"]), *_since_review(ctx, a)]
        return [*new, *_bullets("Answers", a["answers"])]
    return [AUTHOR] if a.get("now") and not a.get("fresh") else []


def _bullets(title, items):
    return [f"- {title}:", *(f"  - {json.dumps(x)}" for x in items)]


def _since_review(ctx, a):
    seen = _review(ctx.plan_dir, a["layer"], a["phase"]).get("seen")
    return changed_since(ctx.plan_dir, plan_docs(ctx), a["phase"], seen)


def reviewed(ctx, a: dict, out: dict) -> dict:
    """Stores the accepted step's findings, numbered past those of the review it checks, and a check's verdicts on its
    run. Returns them as the outcome fields, the verdicts one per answer."""
    given = out["findings"]
    marked = (mark_unlisted(read_json(ctx.plan_dir, "plan.json"), given, plan_rel(ctx))
              if a["layer"] == "outline-review" else given)
    start = _highest(read_planning(ctx.plan_dir)["runs"], a["layer"], a["phase"])
    prefix = "AR" if a["phase"] is None else f"OR{a['phase']}-"
    findings = [{**f, "id": f"{prefix}{n}"} for n, f in enumerate(marked, start + 1)]
    if a.get("step") != "check":
        amend_run(ctx.plan_dir, {"findings": findings})
        return {"findings": findings}
    verdicts = out[OPTIONAL["review"]]
    amend_run(ctx.plan_dir, {"findings": findings, "verdicts": verdicts})
    return {"findings": findings, "verdicts": _fitted(a["answers"], verdicts)}


def _highest(runs, layer, phase):
    """The highest n of the finding ids of the last accepted review and of the check runs after it; 0 while the review
    itself is being stored."""
    held = [r.get("findings") or [] for r in runs[max(last_run(runs, layer, phase, True), 0):]
            if (r["layer"], r.get("phase")) == (layer, phase)]
    ids = [f["id"] for f in chain.from_iterable(held) if f.get("id")]
    return max((int(re.search(r"(\d+)$", x)[1]) for x in ids), default=0)


def _fitted(answers, verdicts):
    """One verdict per answer, in the answers' order; an answer without a verdict it allows gets the failing one."""
    given = first_verdicts(verdicts)
    return [_fit(x, given.get(x["id"])) for x in answers]


def _fit(answer, verdict):
    allowed = FITS[answer["answer"]]
    if verdict and verdict["verdict"] in allowed:
        return verdict
    gave = f"gave {verdict['verdict']}, which a {answer['answer']} answer does not take" if verdict else "gave none"
    return {"id": answer["id"], "verdict": allowed[1], "reason": f"the check {gave}"}


def check_reads(ctx, a: dict, tool: str) -> None:
    """Halts a revise with a finding listing a file tool is denied to read."""
    if not a.get("now"):
        return
    denied = denied_reads(ctx, tool)
    for f in a["now"]:
        for path in _required(ctx, [f]):
            full = os.path.join(ctx.top, path)
            # a `..` after a link makes the spelling's real file another than the normalized path's
            named = (os.path.abspath(full), os.path.realpath(os.path.abspath(full)), os.path.realpath(full))
            glob = next(filter(None, (denied_by(x, denied) for x in named)), None)
            if glob:
                raise Halt("build-error", f"finding {f['id']} lists {path}, which the {tool} revise may not read: "
                                          f"it matches the denied path {glob}")


def answered(ctx, a: dict, after: str | None, res: dict, found: dict) -> dict:
    """found with its finding answers gated and stored on its run, when a holds now findings and the draft passed its
    own gate; any other outcome as it is. res is the draft call; after is the folder it resumed, None for a new
    session."""
    if a.get("now") and found["result"] == "questions":
        amend_run(ctx.plan_dir, {"revise": _revise_record(a, after)})
    if not a.get("now") or found["result"] != "accepted":
        return found
    answers = res["output"].get(OPTIONAL["draft"]) or []
    opened = _opened(ctx.top, [*_earlier_tries(ctx, a), res["folder"], found["folder"]])
    unread = [p for p in _required(ctx, a["now"]) if _rel(ctx, p) not in opened and _creditable(ctx, p)]
    tool = run_tool(read_planning(ctx.plan_dir)["runs"][-1])  # the draft's call, or its items step on the same tool
    problems = revise_problems(a["now"], answers, _changed(ctx, a), unread, tool)
    failed = {"gate": problems, "result": "failed"} if problems else {}
    amend_run(ctx.plan_dir, {"answers": answers, "revise": _revise_record(a, after), **failed})
    return {**found, "result": "failed" if problems else "accepted", "problems": problems, "answers": answers}


def _revise_record(a, after):
    session = "fresh" if a.get("fresh") else "author"
    return {"review": review_layer(a["phase"]), "session": session, "why": _why(a, after)}


def _why(a, after):
    if a.get("other_tool"):
        return "other tool"
    if a.get("fresh"):
        return "check failed"
    if "resume" not in a:
        return "over 50 minutes"
    return "within the hour" if after else "transcript missing"


def _changed(ctx, a):
    seen = _review(ctx.plan_dir, review_layer(a["phase"]), a["phase"]).get("seen")
    return changed_keys(ctx.plan_dir, plan_docs(ctx), seen)


def _rel(ctx, path):
    return os.path.relpath(os.path.join(ctx.top, path), ctx.top)


def _required(ctx, findings):
    """As spelled, and only files of the repository outside the plan folder."""
    skipped = (plan_rel(ctx) + "/", "../")
    paths = dict.fromkeys(chain.from_iterable(f.get("files", []) for f in findings))
    rels = {p: _rel(ctx, p) for p in paths}
    return [p for p, rel in rels.items() if not rel.startswith(skipped) and os.path.isfile(os.path.join(ctx.top, rel))]


def _creditable(ctx, path):
    """False when a link leads path out of the repository: the gate asks for no read of it, though check_reads still
    judges it."""
    real = os.path.realpath(os.path.join(ctx.top, _rel(ctx, path)))
    return real.startswith(os.path.join(os.path.realpath(ctx.top), ""))


def _earlier_tries(ctx, a):
    """Only the tries that ran in the last run's session."""
    runs = read_planning(ctx.plan_dir)["runs"]
    return [os.path.join(ctx.plan_dir, f) for f in session_tries(runs, a["layer"], a["phase"])]


def _opened(top, folders):
    """A subagent's reads count too."""
    streams = [os.path.join(f, "stream.jsonl") for f in dict.fromkeys(folders)]
    reads = chain.from_iterable(opened_files(top, s) for s in streams if os.path.isfile(s))
    return sorted(set(reads))


def _review(plan_dir, layer, phase):
    """The last accepted one; {} when there is none."""
    runs = read_planning(plan_dir)["runs"]
    at = last_run(runs, layer, phase, True)
    return runs[at] if at >= 0 else {}
