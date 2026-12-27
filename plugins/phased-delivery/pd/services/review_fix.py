import itertools
import json
import os
import re

from pd.data.files import load_json, save_json
from pd.data.plan import planned_names, read_plan, read_review
from pd.render.inputs import failed_patch_line, finding_entry, nested, previous_lines, prompt_inputs
from pd.rules.gate import TRIES
from pd.rules import review
from pd.rules.driver import NO_RESULT, PASSES, PRACTICE_CAUSES, build_order, finding_line, stop_why
from pd.services.calls import (call, fork_ask, keep_handoff, keep_patch, prepare_needs, record_charged, route,
                               stage_pair)
from pd.services.carried import NAMES, carried_id, mark, revise_carried, save_findings, settle_failed
from pd.services.gate import Declined
from pd.services.inputs import call_inputs, changed_tests_lines
from pd.services.review_report import (PRACTICE_KINDS, carried_notes, is_test_note, link_carried, new_code_files,
                                       new_file_problems, report_problems, stage_answer_problems, structure_measured,
                                       unanswered, waive, write_review)
from pd.services.run_context import (Halt, changed, file_owners, gated, mark_left, phase_number, phase_record,
                                     plan_check, plan_rel, read_stages, restore, review_suite, say, suite_after_fixes)

REVIEW_FILE = re.compile(r"review(?:-[a-z0-9]+)*-(\d+)\.json")  # a shelved review file and its number


def carry(ctx, action) -> dict:
    """A review gives {found}, a fix {restart}, finish's suite {failed}, its settle {asked, gap} and its finish {}.
    Raises Halt."""
    if action.kind == "review":
        return _review(ctx)
    if action.kind == "fix":
        return _fix(ctx, action.args["found"])
    return {"suite": suite_after_fixes, "settle": _settle, "finish": _finish}[action.args["step"]](ctx, action.args)


def _review(ctx):
    """{found: {(pass, round, index): finding}}; a pass whose review file is written is not run again."""
    old = phase_record(ctx).get("findings", [])
    recorded = {review.entry_key(x)[0] for x in old}
    if "conformance" not in recorded and unanswered(_path(ctx, "conformance"), _new_files(ctx)):
        shelve(ctx, ["conformance"])
    if not os.path.isfile(_path(ctx, "conformance")):
        _phase_review(ctx)
    if not os.path.isfile(_path(ctx, "tests")):
        save_json(_path(ctx, "tests"), {"findings": [], "verdict": "ready"})
    fresh = [p for p in PASSES if p not in recorded]
    # every file is checked and completed before the driver writes into any, so a halt leaves none unrecorded
    saved = {p: _checked(ctx, p, p in fresh) for p in PASSES}
    docs = {**saved, **{p: _completed(ctx, p, saved[p]) for p in fresh}}
    for p in fresh:
        save_json(_path(ctx, p), docs[p])
    found, first = {}, {}
    for p, doc in docs.items():
        found.update({(p, 1, i): f for i, f in enumerate(doc["findings"])})
        first.update({(p, 1, i): s for i, s in review.review_states(doc).items()})
    say(f"review: {len(found)} findings")
    save_findings(ctx, review.round_entries(first, old))
    return {"found": found}


def _path(ctx, kind):
    return os.path.join(ctx.pdir, NAMES[(kind, 1)])


def _phase_review(ctx):
    """Writes the review file; an invalid report is asked for once more."""
    say("review: start")
    lines = _evidence(ctx)
    pinned = ctx.settings.get("review_pair")
    steps = {"work": f"{phase_number(ctx)}:conformance:1", **({"pinned": pinned} if pinned else {})}
    ask = _ask("review", "conformance", None, lines, "review")
    res = _review_call(ctx, ask, route(ctx, "phase-review", prepare_needs(ctx), steps))
    invalid = _discard_invalid(ctx, res)
    if invalid:
        say("review: invalid report; again, told its problems")
        ran = res["pair"]
        res = _review_call(ctx, {**ask, "extra": [*lines, f"- The last report's problems: {invalid}"]},
                           route(ctx, **ran["asked"], held=ran["tool"]))
        again = _discard_invalid(ctx, res)
        if again:
            raise Halt("review-invalid", again)
    if res["exit"] == 8:
        raise Halt("review-capped", "the review call reached its cost cap")


def _discard_invalid(ctx, res):
    if res["exit"]:
        return ""
    if res["protected"]:
        return f"the call changed {', '.join(res['protected'])}: a review may change nothing"
    path = _path(ctx, "conformance")
    problems = "; ".join(filter(None, (report_problems(path), _answer_problems(ctx, path))))
    if problems:
        os.remove(path)
    return problems


def _answer_problems(ctx, path, saved=False):
    """saved: an older review without rulings stands when nothing is carried."""
    doc, carried = load_json(path), review.carried_findings(read_stages(ctx))
    unasked = saved and not carried and "stage_answers" not in doc
    return "; ".join(filter(None, (new_file_problems(path, ctx.top, _new_files(ctx), saved),
                                   "" if unasked else stage_answer_problems(doc, carried))))


def _new_files(ctx):
    return new_code_files(ctx.git, phase_record(ctx)["start_commit"], plan_rel(ctx))


def _review_call(ctx, ask, pair):
    """Writes the review file, but not of a call that changed a protected path; a call that failed to run halts."""
    res = call(ctx, ask, pair)
    if not res["exit"] and not res["protected"]:
        keep_handoff(ctx, res)
        write_review(_path(ctx, "conformance"), res["report"])
    if res["exit"] not in (0, 8):
        raise Halt("build-error", res["stderr"])
    record_charged(ctx, "review", res["pair"], res, {})
    return res


def _evidence(ctx):
    """The reviewer's lines; the suite runs first, unless a passing run is reused."""
    suite = review_suite(ctx) if ctx.settings["suite"] else "Suite: none"
    stages, record = read_stages(ctx), phase_record(ctx)
    unchecked = [sid for sid, s in stages.items() if not s["brief"]["checks"]]
    tested = _path(ctx, "tests")
    failing = read_review(tested)["findings"] if os.path.isfile(tested) else []
    told = [("- Failing new tests, already findings of the tests pass; do not report them: "
             f"{'; '.join(f['evidence'] for f in failing)}")] if failing else []
    mine, unmeasured = structure_measured(ctx, stages, record, plan_rel(ctx))
    listed = [finding_line(f) for f in mine]
    return ["- Stages with no check commands, which only this review checks: " + (", ".join(unchecked) or "none"),
            f"- {suite}", *told, *changed_tests_lines(ctx, record["start_commit"]),
            *nested("New code files", _new_files(ctx), str), "- Measured findings:" + ("" if listed else " none"), *listed,
            "- Not measured: " + (", ".join(unmeasured) or "none")]


def _checked(ctx, kind, fresh):
    """The review file's content; halts on an invalid file. Only the driver writes `by`, so a file whose findings are
    not recorded has none. A fix may delete a file, so answers are checked only until then."""
    path = _path(ctx, kind)
    invalid = report_problems(path) or (fresh and kind == "conformance" and _answer_problems(ctx, path, saved=True))
    if invalid:
        raise Halt("review-invalid", f"{path}: {invalid}")
    doc = read_review(path)
    if (kind == "tests" or fresh) and not all(is_test_note(f) for f in doc["findings"] if "by" in f):
        raise Halt("review-invalid", f"{NAMES[(kind, 1)]} has `by` entries: only the driver writes `by`")
    return doc


def _completed(ctx, kind, doc):
    """doc with what the driver adds: links to the carried findings, its measured findings, a stage for each phase
    finding to fix and the shelved copies' removed-test notes. Added findings come last, as the reviewer's answers give
    findings by index."""
    linked, found = doc, doc["findings"]
    if kind == "conformance":
        stages = read_stages(ctx)
        linked = link_carried({"stage_answers": [], **doc}, review.carried_findings(stages))
        # both: linking changes the action of a finding ruled a question, and adds the stage's own findings
        measured = _driver_findings(ctx, [*doc["findings"], *linked["findings"]])
        owner, last = file_owners(stages), build_order(stages)[-1]
        found = [_on_stage(f, owner, last) for f in [*linked["findings"], *measured]]
    return {**linked, "findings": found + carried_notes(ctx.pdir, NAMES[(kind, 1)], found)}


def _on_stage(f, owner, last):
    if f["stage"] != "phase" or f["action"] not in ("fix", "remove") or "carried_id" in f:
        return f
    return {**f, "stage": next((owner[p] for p in f["fix_paths"] if p in owner), last)}


def _driver_findings(ctx, reviewed):
    """A reviewed mismeasured or plan-gap entry drops the measured finding at its place."""
    stages = read_stages(ctx)
    wrong = {(f["file"], f["line"], f.get("kind")) for f in reviewed if f["action"] in ("mismeasured", "plan-gap")}
    measured = structure_measured(ctx, stages, phase_record(ctx), plan_rel(ctx))[0]
    kept = [m for m in measured if (m["file"], m["line"], m["kind"]) not in wrong]
    types = {}
    for t, ks in PRACTICE_KINDS.items():
        types.update(dict.fromkeys(ks, t))
    owner = file_owners(stages)
    made = [{"type": types[m["kind"]], "severity": "blocking" if m["level"] == "high" else "should-fix",
             "stage": owner.get(m["file"], "phase"),
             "file": m["file"], "line": m["line"], "action": table_action(m), "kind": m["kind"], "level": m["level"],
             "evidence": f"{m['level']} {m['kind']} {m['name']} {m['metric']} {m['value']}/{m['limit']}: {m['detail']}",
             "fix_paths": [m["file"]], "removes": [], "by": "driver"}
            for m in kept]
    return sorted(made, key=lambda f: (f["file"], f["line"], f["kind"]))


def table_action(m):
    return "note" if m["level"] == "low" and m["kind"] != "growth" and not m["edited"] else "fix"


def _fix(ctx, found):
    """{restart: the stage a finding's revision reopened, or None}. Plans again after each step, as an earlier fix may
    resolve a later stage's measured finding."""
    while True:
        status = {review.entry_key(x): x["status"] for x in phase_record(ctx).get("findings", [])}
        still = {k: f for k, f in found.items() if status.get(k) == "open"}
        stages = read_stages(ctx)
        shown = ({(m["file"], m["kind"])
                  for m in structure_measured(ctx, stages, phase_record(ctx), plan_rel(ctx))[0]}
                 if review.measured(still) else None)
        steps = review.fix_plan(still, stages, None if shown is None else review.still_measured(still, shown),
                                planned_names(ctx.plan_dir), plan_rel(ctx))
        if steps and steps[0].action == "plan-gap":
            _plan_gap(ctx, steps, found)
            continue
        restart = _fix_step(ctx, steps[0], found) if steps else None
        if restart or not steps:
            return {"restart": restart}


def _fix_step(ctx, step, found, led: review.Led = review.AS_PLANNED):
    """Returns the stage the first revision reopened, or None."""
    sid, keys = step.stage, step.keys
    named = ", ".join(f"{p} {i}" for p, _, i in keys)
    if step.action == "fixed":
        mark(ctx, keys, "fixed")
        say(f"fix {sid}: findings {named} no longer measured")
        return None
    try:
        if step.action == "revise":
            lines = led.lines or [f"{review.describe(found[k], 'open')}; fix_paths: "
                                  f"{', '.join(found[k]['fix_paths'])}" for k in keys]
            return _unfixed(ctx, sid, keys, lines, led.named)
        say(f"fix {sid}: findings {named}")
        base = ctx.git.head()
        then = _ladder(ctx, review.FixTry(sid, keys, [{**found[k], "stage": sid} for k in keys],
                                          moved=step.action == "move"))
        if not then:
            _note_removed(ctx, sid, keys[0], base)
            return mark(ctx, keys, "fixed")
    except Halt as h:
        return _step_halted(ctx, step, h)
    return next(filter(None, (_fix_step(ctx, s, found, a) for s, a in then)), None)


def _step_halted(ctx, step, h):
    """None for a step whose findings the failure settles, else raises h."""
    if not h.final:
        restore(ctx)  # a rerun starts from a clean tree
        mark_left(ctx)
    if h.final or settle_failed(ctx, step.keys, h.reason, False):
        raise h.at("fix", step.stage)


def _note_removed(ctx, sid, key, base):
    """Adds a note to the review file of key for each test the committed fix removed from its outside test files."""
    attempts = read_stages(ctx)[sid]["record"].get("attempts") or [{}]
    paths = attempts[-1].get("tests_outside", [])
    notes = [{"type": "test", "severity": "should-fix", "stage": sid, "file": t["file"], "line": 0, "action": "note",
              "evidence": f"the fix removed the test {t['name']}", "level": "medium", "by": "driver", "fix_paths": [],
              "removes": []} for t in ctx.gate.measurer.removed_tests(ctx.top, base, paths)]
    path = os.path.join(ctx.pdir, NAMES[key[:2]])
    doc = read_review(path)
    had = doc["findings"]
    save_json(path, {**doc, "findings": had + notes})
    added = {(*key[:2], len(had) + i): "noted" for i in range(len(notes))}
    save_findings(ctx, review.round_entries(added, phase_record(ctx).get("findings", [])))


def _plan_gap(ctx, steps, found):
    """Settles the carried findings of the plan-gap steps; halts plan-gap for the others, as only a plan change can
    settle a removed contract."""
    gaps = [s for s in steps if s.action == "plan-gap"]
    keys = settle_failed(ctx, list(itertools.chain.from_iterable(s.keys for s in gaps)), "plan-gap", False)
    if keys:
        mark(ctx, keys, "asked")
        sid = next(s.stage for s in gaps if set(s.keys) & set(keys))
        raise Halt("plan-gap", "\n".join(review.describe(found[k], "asked") for k in keys)).at("fix", sid)


def _ladder(ctx, fix):
    """The follow-ups the fix leads to, [] once committed."""
    stages = read_stages(ctx)
    while True:
        why, fix = _fix_try(ctx, fix)
        mark_left(ctx)  # its checks, commit and restore are no edits of the user's
        verdict, what = review.after_fix(fix, why, stages)
        if verdict == "up" and _same(_fix_pair(ctx, fix, 1, _prompt(ctx, fix)), fix.pair):
            # no step above the top row: decided as after the tries one step up
            verdict, what = review.after_fix(fix._replace(tries=2 * TRIES - 1), why, stages)
        if verdict == "fixed":
            return []
        if verdict == "revise":
            break
        if verdict == "halt":
            raise Halt("fix-failed", what)
        if verdict == "move":
            say(f"fix {fix.stage}: the fix needs {', '.join(fix.outside)}: each finding goes where covered")
            return review.follow_ups(fix.stage, what, fix.named)
        up = {"again": fix.up, "up": 1}[verdict] if verdict != "climb" else _rung(ctx, fix)
        if up is None:
            break
        say(f"fix {fix.stage}: {why}; " + {"again": "again on the same pick", "up": "again one step up",
                                              "climb": "up the stage's ladder"}[verdict])
        fix = fix._replace(tries=fix.tries + 1, up=up)
    return review.follow_ups(fix.stage, ([], (what, fix.keys)), fix.named)


def _prompt(ctx, fix):
    return prompt_inputs(call_inputs(ctx, fix.stage, "fix", _fix_lines(fix)), "fix", fix.stage)[0]


def _same(pair, other):
    return (pair["model"], pair["effort"]) == (other["model"], other["effort"])


def _rung(ctx, fix):
    """The next step up at whose pair the stage may try, or None when the ladder is used up: a ladder moved fewer steps
    than asked repeats its last pair."""
    sid, up, below = fix.stage, fix.up + 1, fix.pair
    inputs = _prompt(ctx, fix)
    while True:
        pair = _fix_pair(ctx, fix, up, inputs)
        if _same(pair, below):
            return None
        # a pair the stage used up at this revision is passed over, not the end of the ladder
        if gated("can-try", ctx.gate.can_try, sid, pair["model"], pair["effort"])[0]:
            return up
        below, up = pair, up + 1


def _fix_try(ctx, fix):
    """(why it failed or '', fix with what the try gave). A failed or rejected try keeps its diff and is undone."""
    sid, found = fix.stage, fix.found
    extra = _fix_lines(fix)
    prepared = call_inputs(ctx, sid, "fix", extra)
    pair = _fix_pair(ctx, fix, fix.up, prompt_inputs(prepared, "fix", sid)[0])
    flags = {"fix": True, "role": "fixer", "fix_tests": review.fix_tests(found)}
    res = call(ctx, {**_ask(f"fix-{sid}", "fix", sid, extra, sid), "keep_briefs": True, "flags": flags,
                     "prepared": prepared, **fork_ask(ctx, sid, pair)}, pair)
    pair = res["pair"]
    logged = record_charged(ctx, sid, pair, res, flags)
    if res["process_exit"] not in (0, 8):
        raise Halt("build-error", res["stderr"])
    report = res["report"] or {}
    stopped = stop_why(report)
    reason = (report["reason"] or {}) if stopped else {}
    decision = reason.get("decision") and review.phase_decision(reason["decision"], read_plan(ctx.plan_dir).plan["decisions"], sid)
    why = (stopped or (res["edited"] and f"edited {', '.join(res['protected'])}")
           or {"accepted": "", "error": res["stderr"]}.get(logged["result"], json.dumps(logged))
           or _commit(ctx, sid))
    keep_handoff(ctx, res, bool(why))
    if not why:
        return "", fix._replace(high=[], pair=pair, patch=None)
    kept = keep_patch(ctx, res["folder"], changed(ctx)) if logged["result"] in ("accepted", "failed") else None
    if logged["result"] == "accepted":
        gated("reject", ctx.gate.reject, sid, why)
        say(f"stage {sid}: rejected after its checks passed: {why}")
    restore(ctx)
    tried = read_stages(ctx)[sid]["record"].get("attempts", [])[-1:]
    return why, fix._replace(
        tried=tried, high=[f for f in logged["measured"] if f["level"] == "high"], pair=pair, patch=kept,
        stopped=bool(stopped), outside=reason.get("paths", []),
        named=decision and {"decision": decision, "why": stopped})


def _fix_pair(ctx, fix, up, inputs):
    sid, pins = fix.stage, ctx.settings.get("stage_pairs", {})
    steps = {"up": up, **({"pinned": pins[sid]} if sid in pins else {})}
    return stage_pair(ctx, sid, read_stages(ctx)[sid], inputs, steps, fix.found)


def _fix_lines(fix):
    listed = [finding_entry(f, "  - ") for f in fix.found]
    return ["- Findings:", *listed, *previous_lines(fix.high, fix.tried),
            *([failed_patch_line(fix.patch)] if fix.patch else [])]


def _commit(ctx, sid):
    """'' when the fix is committed, else why not."""
    try:
        sha = gated("commit", ctx.gate.commit, sid, ctx.settings["subject_suffix"], ctx.settings["trailers"])
    except Halt as h:
        if isinstance(h.__cause__, Declined):
            return "the fix changed none of the stage's files"
        raise
    say(f"stage {sid}: committed {sha}")
    return ""


def _unfixed(ctx, sid, keys, lines, named=None):
    """The reopened stage; None when the findings are noted instead. named is the plan decision the fixer gave, None
    without one: when the reviser confirms it, the findings are waived."""
    verdict, passes = review.after_unfixed(phase_record(ctx), keys)
    if verdict == "noted":
        say(f"fix {sid}: failed, the review was restarted once already")
        return mark(ctx, settle_failed(ctx, keys, "practice-unresolved", False), "noted")
    listed = "\n".join(lines)
    say(f"stage {sid}: revising for its measured findings")
    ask, pair = _revision(ctx, sid, listed)
    if carried_id(ctx, keys[0]) is not None:
        revise_carried(ctx, ask, pair, keys)
        word, confirmed = "revised", None
    else:
        word, confirmed = _revise(ctx, (ask, pair), listed)
    if word == "unchanged" and named and confirmed is True:
        say(f"fix {sid}: the reviser confirmed {named['decision']}: noted")
        waive([(os.path.join(ctx.pdir, NAMES[k[:2]]), k[2]) for k in keys], named)
        return mark(ctx, keys, "noted")
    if word == "unchanged":
        raise Halt("practice-unresolved", f"stage {sid}: the reviser changed nothing for:\n{listed}")
    shelve(ctx, passes)
    path = os.path.join(ctx.pdir, "phase.json")
    doc = load_json(path)
    save_json(path, {**doc, "record": {**doc["record"], "review_restarts": 1}})
    return sid


def _revision(ctx, sid, listed):
    """(ask, pair) of the reviser call for stage sid's listed findings."""
    problem = f"practice: stage {sid}\n{listed}\n{PRACTICE_CAUSES}"
    ask = _ask("revise", "revise", sid, [f"- Problem: {problem}"], "revise")
    return ask, route(ctx, "revise", {}, {"work": f"{phase_number(ctx)}:{sid}"})


def _revise(ctx, revision, listed):
    """(the reviser's word, its decision_confirmed); halts when it escalates or the plan check fails."""
    ask, pair = revision
    sid = ask["sid"]
    report = _reviser(ctx, ask, pair)
    word, line = review.reviser_answer(report)
    if not word:  # an escalate line, or none
        raise Halt("practice-unresolved", f"stage {sid}: the reviser escalated: {line or NO_RESULT}\n{listed}")
    failed = plan_check(ctx)
    if failed:
        raise Halt("revise-failed", failed)
    return word, report.get("decision_confirmed")


def revise(ctx, ask: dict, pair: dict) -> tuple[str | None, str]:
    """The answer as review.reviser_answer gives it; Halt build-error when the call fails."""
    return review.reviser_answer(_reviser(ctx, ask, pair))


def _reviser(ctx, ask, pair):
    """{result: None} when the call left no report; Halt build-error when it fails."""
    res = call(ctx, ask, pair)
    keep_handoff(ctx, res)
    if res["exit"] not in (0, 8):
        raise Halt("build-error", res["stderr"])
    record_charged(ctx, ask["what"], res["pair"], res, {})
    return res["report"] or {"result": None}


def shelve(ctx, passes) -> None:
    """Put the review files of passes aside and drop their findings entries, so they review the phase again."""
    present = {key: name for key, name in NAMES.items()
               if key[0] in passes and os.path.isfile(os.path.join(ctx.pdir, name))}
    if not present:
        return
    # the highest number so far, so a shelving that lacked some file never overwrites an older one
    n = 1 + max((int(m.group(1)) for m in map(REVIEW_FILE.fullmatch, os.listdir(ctx.pdir)) if m), default=0)
    for name in present.values():
        os.rename(os.path.join(ctx.pdir, name), os.path.join(ctx.pdir, f"{name[:-5]}-{n}.json"))
    save_findings(ctx, [x for x in phase_record(ctx).get("findings", []) if review.entry_key(x)[:2] not in present])


def _settle(ctx, _args):
    """{asked, gap}."""
    left = [review.entry_key(x) for x in phase_record(ctx).get("findings", []) if x["status"] == "open"]
    found = {k: load_json(os.path.join(ctx.pdir, NAMES[k[:2]]))["findings"][k[2]] for k in left}
    ask = [k for k in left if review.left_open(k, found[k]) == "asked"]
    mark(ctx, [k for k in left if k not in ask], "noted")
    if not ask:
        return {"asked": [], "gap": False}
    mark(ctx, ask, "asked")
    say(f"review: asked {len(ask)} findings")
    return {"asked": [review.describe(found[k], "asked") for k in ask],
            "gap": any(found[k]["action"] == "plan-gap" for k in ask)}


def _finish(ctx, _args):
    gated("finish", ctx.gate.finish, False, ctx.settings["trailers"])
    return {}


def _ask(label, kind, sid, extra, what):
    return {"label": label, "kind": kind, "sid": sid, "extra": extra, "keep_briefs": False, "what": what,
            "flags": {}}
