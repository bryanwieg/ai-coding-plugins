"""A revise after a review and its reviewer check: the ids of a review's findings, the gate of a revise's finding
answers, the check step's args, input and verdicts, and the revise and check runs in planning.json."""

import json
import os
import re
from itertools import chain

from pd.data.plan import OPTIONAL
from pd.effects.stream_reads import tool_reads, tool_uses
from pd.rules.plan_driver import mark_unlisted
from pd.rules.plan_entries import changed_entries
from pd.rules.revise_gate import revise_problems
from pd.services.plan_sessions import changed_input, plan_hashes, read_json, read_planning, resumable
from pd.services.run_context import plan_rel
from pd.services.run_phase import save_json

REVIEW_OF = {"plan": "architecture", "outline": "outline-review"}  # the review whose now findings a layer revises
FITS = {"changed": ("resolved", "not resolved"), "disputed": ("withdrawn", "upheld")}  # each answer's verdicts
AUTHOR = ("- Revise rules: each finding is decided; change the entries so it no longer holds; open the lines it cites "
          "before answering; dispute it only with a path:line that shows it false. Answer each now finding by its id "
          "in finding_answers.")  # D13 of the spec: the author's revise, in the planning guides' words


def plan_docs(ctx) -> dict:
    """The run's documents {spec, design}: each one's path, or None."""
    return {"spec": ctx.args.spec, "design": ctx.args.design}


def amend_run(plan_dir: str, fields: dict) -> None:
    """planning.json's last run, the call just made, with the driver's fields."""
    doc = read_planning(plan_dir)
    runs = [*doc["runs"][:-1], {**doc["runs"][-1], **fields}]
    save_json(os.path.join(plan_dir, "planning.json"), {**doc, "runs": runs})


def call_args(ctx, a: dict) -> dict:
    """The action args a as called: a fresh revise's first try with no resume, its retries continuing the failed fresh
    session; a check with resume {after, pick} from its after and pair when that session's transcript is in the config
    folder, else none, and it starts a new session."""
    if a.get("fresh") and not a.get("retry"):
        return {k: v for k, v in a.items() if k != "resume"}
    held = {"resume": {"after": a["after"], "pick": a["pair"]}} if a.get("step") == "check" and a.get("after") else {}
    return {**a, **held} if held and resumable(ctx.plan_dir, ctx.models.config, {**a, **held}) else a


def answer_lines(ctx, a: dict, after: str | None) -> list[str]:
    """The input lines after the Problems, Verdicts and Findings of action args a: a check's answers, after, in a new
    session, its answered findings and the entries changed since the review; the author's rules on a revise of now
    findings."""
    if a.get("step") == "check":
        new = [] if after else [*_bullets("Findings", a["answered"]), *_since_review(ctx, a)]
        return [*new, *_bullets("Answers", a["answers"])]
    return [AUTHOR] if a.get("now") and not a.get("fresh") else []


def _bullets(title, items):
    return [f"- {title}:", *(f"  - {json.dumps(x)}" for x in items)]


def _since_review(ctx, a):
    """The Changed lines of check args a since its review's own run saw."""
    folder = _review(ctx.plan_dir, a["layer"], a["phase"]).get("folder")
    return changed_input(ctx.plan_dir, plan_docs(ctx), {"resume": {"after": folder}, "phase": a["phase"]})


def reviewed(ctx, a: dict, out: dict) -> dict:
    """The outcome fields of the accepted review or check step of action args a whose output is out, stored on its
    run: its findings, an outline review's unlisted ones marked plan, numbered past those of the review it checks; a
    check's verdicts too, the outcome's one per answer."""
    given = out["findings"]
    marked = mark_unlisted(read_json(ctx.plan_dir, "plan.json"), given) if a["layer"] == "outline-review" else given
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
    """The highest n of the finding ids of layer's last accepted review for phase and of the check runs after it; 0
    while the review itself is being stored."""
    held = [r.get("findings") or [] for r in runs[max(_review_at(runs, layer, phase), 0):]
            if (r["layer"], r.get("phase")) == (layer, phase)]
    ids = [f["id"] for f in chain.from_iterable(held) if f.get("id")]
    return max((int(re.search(r"(\d+)$", x)[1]) for x in ids), default=0)


def _fitted(answers, verdicts):
    """One verdict per answer, in the answers' order: the check's first for its id when it is one the answer allows,
    else the failing one the answer allows, with a reason saying so."""
    given = {v["id"]: v for v in reversed(verdicts)}
    return [_fit(x, given.get(x["id"])) for x in answers]


def _fit(answer, verdict):
    allowed = FITS[answer["answer"]]
    if verdict and verdict["verdict"] in allowed:
        return verdict
    gave = f"gave {verdict['verdict']}, which a {answer['answer']} answer does not take" if verdict else "gave none"
    return {"id": answer["id"], "verdict": allowed[1], "reason": f"the check {gave}"}


def answered(ctx, a: dict, after: str | None, res: dict, found: dict) -> dict:
    """found, the outcome of the revise of action args a whose draft call was res, resuming the after folder or, for
    None, a new session, with its finding answers gated and, with the revise record, stored on its run, when a holds
    now findings and the draft passed its own gate; any other outcome as it is."""
    if not a.get("now") or found["result"] != "accepted":
        return found
    answers = res["output"].get(OPTIONAL["draft"]) or []
    opened = _opened(ctx.top, [res["folder"], found["folder"]])
    problems = revise_problems(a["now"], answers, _changed(ctx, a), _required(ctx, a["now"]), opened)
    failed = {"gate": problems, "result": "failed"} if problems else {}
    amend_run(ctx.plan_dir, {"answers": answers, "revise": _revise_record(a, after), **failed})
    return {**found, "result": "failed" if problems else "accepted", "problems": problems, "answers": answers}


def _revise_record(a, after):
    session = "fresh" if a.get("fresh") else "author"
    return {"review": REVIEW_OF[a["layer"]], "session": session, "why": _why(a, after)}


def _why(a, after):
    """Why the revise of args a, resuming the after folder or None, ran in the session it did."""
    if a.get("fresh"):
        return "check failed"
    if "resume" not in a:
        return "over 50 minutes"
    return "within the hour" if after else "transcript missing"


def _changed(ctx, a):
    """The entry keys whose hash now differs from what the review the revise of args a answers saw."""
    seen = _review(ctx.plan_dir, REVIEW_OF[a["layer"]], a["phase"]).get("seen") or {}
    return changed_entries(seen, plan_hashes(ctx.plan_dir, plan_docs(ctx)))


def _required(ctx, findings):
    """The paths findings list that are files of the repository outside the plan folder."""
    inside = plan_rel(ctx) + "/"
    paths = dict.fromkeys(chain.from_iterable(f.get("files", []) for f in findings))
    return [p for p in paths if not p.startswith(inside) and os.path.isfile(os.path.join(ctx.top, p))]


def _opened(top, folders):
    """The repository paths the Read tool uses in the folders' stream.jsonl read, a subagent's too."""
    streams = [os.path.join(f, "stream.jsonl") for f in dict.fromkeys(folders)]
    uses = chain.from_iterable(tool_uses(s) for s in streams if os.path.isfile(s))
    reads = chain.from_iterable(tool_reads(top, b)[0] for b in uses)
    return sorted({path for path, _, _ in reads})


def _review(plan_dir, layer, phase):
    """layer's last accepted review run for phase, {} when there is none."""
    runs = read_planning(plan_dir)["runs"]
    at = _review_at(runs, layer, phase)
    return runs[at] if at >= 0 else {}


def _review_at(runs, layer, phase):
    """The index of layer's last accepted run for phase whose step is not check, -1 when there is none."""
    found = [i for i, r in enumerate(runs) if (r["layer"], r.get("phase"), r["result"]) == (layer, phase, "accepted")
             and r.get("step") != "check"]
    return found[-1] if found else -1
