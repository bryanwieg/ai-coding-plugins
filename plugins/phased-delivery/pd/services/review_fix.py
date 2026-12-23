"""The review, fix and finish actions of the driver: review passes and their recorded findings, fixes up the ladder,
the reviser for what a fix cannot reach, the suite and the settling of what is left open."""

import itertools
import json
import os
import re

from pd.data.files import load_json, save_json
from pd.data.plan import planned_names, read_plan, read_review
from pd.data.records import set_findings
from pd.data.settings import load_settings
from pd.render.inputs import failed_patch_line, nested, previous_lines, prompt_inputs
from pd.rules.gate import TRIES
from pd.rules import review
from pd.rules.driver import NO_RESULT, PRACTICE_CAUSES, finding_line, stop_why
from pd.rules.load import needs
from pd.rules.routing import is_top
from pd.services.calls import call, fork_ask, keep_handoff, keep_patch, record_charged, route, stage_pair
from pd.services.gate import Declined
from pd.services.inputs import call_inputs, changed_tests_lines
from pd.services.load import by_driver, dimensions
from pd.services.review_report import (PRACTICE_KINDS, carried_notes, is_test_note, new_code_files, new_file_problems,
                                       report_problems, waive, write_review)
from pd.services.run_context import (Halt, changed, file_owners, gated, mark_left, phase_number, phase_record,
                                     plan_check, plan_rel, read_stages, restore, review_suite, say, suite_after_fixes)

NAMES = {("conformance", 1): "review.json", ("structure", 1): "review-structure.json",
         ("conformance", 2): "review-r2.json", ("structure", 2): "review-structure-r2.json",
         ("tests", 1): "review-tests.json"}
LABELS = {"structure": "code-reviewer"}  # a pass's call label, when not its review file's name (D5)
STRUCTURE_MEASURED = {"limit", "growth", "split", "dense", "boundary", "lint"}  # the kinds the review rules on
STAGE_KINDS = ("skeleton", "interfaces", "internals", "tests", "integration", "docs")
REVIEW_FILE = re.compile(r"review(?:-[a-z0-9]+)*-(\d+)\.json")  # a shelved review file and its number
_FIRST = {"up": 0, "high": [], "tried": [], "patch": None, "stopped": False, "outside": [], "named": None}  # a fix's first try: no step up, no try before it


def carry(ctx, action) -> dict:
    """Carry out a review, fix or finish action: review {found}, fix {restart}, finish's suite {failed} and settle
    {asked, gap}, its finish {}. Raises Halt."""
    if action.kind == "review":
        return _review(ctx, action.args["round"], action.args["passes"])
    if action.kind == "fix":
        return _fix(ctx, action.args)
    return {"suite": suite_after_fixes, "settle": _settle, "finish": _finish}[action.args["step"]](ctx, action.args)


# ---- review

def _review(ctx, rnd, passes):
    """Run round rnd of the passes not yet written and record their findings: {found: {(pass, round, index): f}}."""
    stages = read_stages(ctx)
    names = {p: NAMES[(p, rnd)] for p in passes}
    for p, name in names.items():
        if not os.path.isfile(os.path.join(ctx.pdir, name)):
            say(f"{name[:-5]}: start")
            _pass(ctx, stages, p, rnd)
    old = phase_record(ctx).get("findings", [])
    # every file is checked and ruled before the driver writes into any, so a halt leaves none unrecorded
    reviewed = {p: _checked(ctx, (p, rnd), old) for p in names}
    # round 2 has no reviewer: round 1's rulings drop its driver findings
    rulings = {p: _checked(ctx, (p, 1), old) if rnd == 2 and p != "conformance" else fs for p, fs in reviewed.items()}
    fresh = {p: [] if p in ("conformance", "tests") else _driver_findings(ctx, rulings[p]) for p in names
             if not _recorded(old, p, rnd)}
    # a shelved pass's removed-test notes come back after its other findings
    loaded = {p: fs + fresh[p] + carried_notes(ctx.pdir, names[p], fs) if p in fresh else fs for p, fs in reviewed.items()}
    found = {}
    for p, fs in loaded.items():
        found.update({(p, rnd, i): f for i, f in enumerate(fs)})
    say(f"review round {rnd}: {len(found)} findings")
    for p in (p for p in names if loaded[p] is not reviewed[p]):
        path = os.path.join(ctx.pdir, names[p])
        save_json(path, {**load_json(path), "findings": loaded[p]})
    _save_findings(ctx, review.round_entries(found, old)[1])
    return {"found": found}


def _pass(ctx, stages, kind, rnd, standard=None):
    """One review pass; a premium call stopped at its cap reruns once on the standard review pick."""
    name = NAMES[(kind, rnd)]
    path = os.path.join(ctx.pdir, name)
    if kind == "tests" or (kind != "conformance" and rnd == 2):
        save_json(path, {"findings": [], "verdict": "ready"})
        return None
    steps = {"work": f"{phase_number(ctx)}:{kind}:{rnd}"}
    lines, routed = (_conformance(ctx, stages, steps) if kind == "conformance"
                     else (_practice(ctx, stages, rnd), route(ctx, "pass", {}, steps)))
    pair = route(ctx, "review", {}, steps, held=standard) if standard else routed
    ask = {**_ask(LABELS.get(kind, name[:-5]), kind, None, lines, "review"), "file": name}
    res = _review_call(ctx, ask, pair)
    invalid = _invalid(ctx, ask, res)
    if invalid:
        say(f"{name[:-5]}: invalid report; again, told its problems")
        if os.path.exists(path):  # not written for a call that changed a protected path
            os.remove(path)
        ran = res["pair"]
        res = _review_call(ctx, {**ask, "extra": [*lines, f"- The last report's problems: {invalid}"]},
                           route(ctx, **ran["asked"], held=ran["tool"]))
        again = _invalid(ctx, ask, res)
        if again:
            raise Halt("review-invalid", again)
    if res["exit"] == 8 and res["pair"]["premium"] and not standard:
        say(f"{name[:-5]}: the premium call reached its cost cap; again on the standard review pick")
        return _pass(ctx, stages, kind, rnd, res["pair"]["tool"])
    if res["exit"] == 8:
        raise Halt("review-capped", f"the {name[:-5]} call reached its cost cap")


def _invalid(ctx, ask, res):
    """Why an exit-0 call's review does not stand: the protected paths it changed, else its report's problems."""
    if res["exit"]:
        return ""
    if res["protected"]:
        return f"the call changed {', '.join(res['protected'])}: a review may change nothing"
    path = os.path.join(ctx.pdir, ask["file"])
    return "; ".join(filter(None, (report_problems(path), _answer_problems(ctx, ask["kind"], path))))


def _answer_problems(ctx, kind, path):
    """The problems of a conformance review's answers for the phase's new code files; no other pass gives any."""
    if kind != "conformance":
        return ""
    return new_file_problems(path, ctx.top, new_code_files(ctx.git, phase_record(ctx)["start_commit"], plan_rel(ctx)))


def _review_call(ctx, ask, pair):
    """One review call, charged: its result, its review file written from an exit-0 report, but not of a call that
    changed a protected path; a call that failed to run halts."""
    res = call(ctx, ask, pair)
    if not res["exit"] and not res["protected"]:
        keep_handoff(ctx, res)
        write_review(os.path.join(ctx.pdir, ask["file"]), res["report"])
    if res["exit"] not in (0, 8):
        raise Halt("build-error", res["stderr"])
    record_charged(ctx, "review", res["pair"], res, {})
    return res


def _conformance(ctx, stages, steps):
    """(lines, pair) of the conformance pass: the suite runs (or is reused) first; review, or top for the hardest."""
    suite = review_suite(ctx) if ctx.settings["suite"] else "Suite: none"
    unchecked = [sid for sid, s in stages.items() if not s["brief"]["checks"]]
    named = set("+".join(s["brief"].get("kind") or "" for s in stages.values()).split("+"))
    base = phase_record(ctx)["start_commit"]
    loads = [needs(dimensions(s["brief"], ctx.git, base, by_driver(s))) for s in stages.values()]
    tested = os.path.join(ctx.pdir, NAMES[("tests", 1)])
    failing = read_review(tested)["findings"] if os.path.isfile(tested) else []
    told = [("- Failing new tests, already findings of the tests pass; do not report them: "
             f"{'; '.join(f['evidence'] for f in failing)}")] if failing else []
    lines = ["- Stages with no check commands, which only this review checks: " + (", ".join(unchecked) or "none"),
             "- Stage kinds in this phase: " + (", ".join(k for k in STAGE_KINDS if k in named) or "none"),
             f"- {suite}", *told, *changed_tests_lines(ctx, base),
             *nested("New code files", new_code_files(ctx.git, base, plan_rel(ctx)), str)]
    pinned = ctx.settings.get("review_pair")
    if pinned:
        return lines, route(ctx, "review", {}, {**steps, "pinned": pinned})
    return lines, route(ctx, "top" if is_top(loads) else "review", {}, steps)


def _practice(ctx, stages, rnd):
    """The input lines of the structure pass's round rnd."""
    mine, unmeasured = _measure(ctx, stages)
    listed = [finding_line(f) for f in mine]
    return [f"- Round: {rnd}", "- Measured:" + ("" if listed else " none"), *listed,
            "- Not measured: " + (", ".join(unmeasured) or "none")]


def _measure(ctx, stages):
    """(findings of the structure pass's kinds, paths not measured): the phase's brief files measured from its
    start."""
    rec, inside = phase_record(ctx), plan_rel(ctx) + "/"
    briefs = [s["brief"] for s in stages.values()]
    files = itertools.chain.from_iterable(b["files"] for b in briefs)
    paths = list(dict.fromkeys(f["path"] for f in files
                               if f["path"] not in rec["preexisting"] and not (f["path"] + "/").startswith(inside)))
    measurer = ctx.gate.measurer
    existing = measurer.plan_existing(ctx.plan_dir)
    scopes = [measurer.stage_scope(b, existing) for b in briefs]
    scope = {"allow": list(itertools.chain.from_iterable(s["allow"] for s in scopes)),
             "contract_paths": sorted(set(itertools.chain.from_iterable(s["contract_paths"] for s in scopes))),
             "provided": sorted(set(itertools.chain.from_iterable(s["provided"] for s in scopes)))}
    result = measurer.measure(ctx.top, rec["start_commit"], paths, load_settings(ctx.top, ctx.plan_dir), scope)
    return [f for f in result["findings"] if f["kind"] in STRUCTURE_MEASURED], result["not_measured"]


def _checked(ctx, key, old):
    """The findings of the pass key, its (kind, round), checked; only the driver writes `by`, so a conformance file
    or a new one has none. The fixes of recorded findings may add code files, so those answers stay as they were."""
    kind, rnd = key
    name = NAMES[key]
    path = os.path.join(ctx.pdir, name)
    fresh = not _recorded(old, kind, rnd)
    invalid = report_problems(path) or (fresh and _answer_problems(ctx, kind, path))
    if invalid:
        raise Halt("review-invalid", invalid)
    findings = read_review(path)["findings"]
    if (kind in ("conformance", "tests") or fresh) and not all(is_test_note(f) for f in findings if "by" in f):
        raise Halt("review-invalid", f"{name} has `by` entries: only the driver writes `by`")
    return findings


def _recorded(old, kind, rnd):
    return any(review.entry_key(x)[:2] == (kind, rnd) for x in old)


def _driver_findings(ctx, reviewed):
    """The structure pass's measured findings as review findings by the decision table, ordered by file, line and
    kind; a reviewed mismeasured or plan-gap entry drops one."""
    stages = read_stages(ctx)
    wrong = {(f["file"], f["line"], f.get("kind")) for f in reviewed if f["action"] in ("mismeasured", "plan-gap")}
    kept = [m for m in _measure(ctx, stages)[0] if (m["file"], m["line"], m["kind"]) not in wrong]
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
    """The decision table's action: high, medium, growth and low on edited code are fixed."""
    return "note" if m["level"] == "low" and m["kind"] != "growth" and not m["edited"] else "fix"


# ---- fix

def _fix(ctx, args):
    """Carry out the fix plan of args' round and found a step at a time, planning again after each, as an earlier fix
    may resolve a later stage's measured finding: {restart: the stage a finding's revision reopened, or None}."""
    while True:
        status = {review.entry_key(x): x["status"] for x in phase_record(ctx).get("findings", [])}
        still = {k: f for k, f in args["found"].items() if status.get(k) == "open"}
        stages = read_stages(ctx)
        shown = ({(m["file"], m["kind"]) for m in _measure(ctx, stages)[0]}
                 if review.measured(still) else None)
        steps = review.fix_plan(still, stages, None if shown is None else review.still_measured(still, shown),
                                planned_names(ctx.plan_dir), plan_rel(ctx))
        if steps and steps[0].action == "plan-gap":
            _plan_gap(ctx, steps, args["found"])
        restart = _fix_step(ctx, steps[0], args) if steps else None
        if restart or not steps:
            return {"restart": restart}


def _fix_step(ctx, step, args, led=review.AS_PLANNED):
    """One step of the fix plan of args' round and found, LED the (verdict, what, named) a fix gave it, then the steps
    it leads to, each placing its own halt; the stage the first revision reopened, or None."""
    sid, keys, found, rnd = step.stage, step.keys, args["found"], args["round"]
    named = ", ".join(f"{p} {i}" for p, _, i in keys)
    if step.action == "fixed":
        _mark(ctx, keys, "fixed")
        say(f"fix {sid}: findings {named} no longer measured")
        return None
    try:
        if led[0] == "halt":
            raise Halt("fix-failed", led[1])
        if step.action == "revise":
            return _unfixed(ctx, sid, keys, led[1] or [f"{review.describe(found[k], 'open')}; fix_paths: "
                                                       f"{', '.join(found[k]['fix_paths'])}" for k in keys], led[2])
        say(f"fix {sid}: findings {named}")
        base = ctx.git.head()
        then = _ladder(ctx, {"stage": sid, "keys": keys, "found": [{**found[k], "stage": sid} for k in keys],
                             "tries": 0, "routed": rnd == 1, "moved": step.action == "move"})
        if not then:
            _note_removed(ctx, sid, keys[0], base)
            return _mark(ctx, keys, "fixed")
    except Halt as h:
        if not h.final:
            restore(ctx)  # a rerun starts from a clean tree
            mark_left(ctx)
        if h.final or review.fix_halt(rnd, h.reason) == "halt":
            raise h.at("fix", sid)
        say(f"fix {sid}: failed in round 2, noted")
        return _mark(ctx, keys, "noted")  # round 2 is the last: its failed fix is only reported
    return next(filter(None, (_fix_step(ctx, s, args, a) for s, a in then)), None)


def _note_removed(ctx, sid, key, base):
    """Note each test the committed fix removed from its outside test files in key's pass and round, never measured."""
    attempts = read_stages(ctx)[sid]["record"].get("attempts") or [{}]
    paths = attempts[-1].get("tests_outside", [])
    notes = [{"type": "test", "severity": "should-fix", "stage": sid, "file": t["file"], "line": 0, "action": "note",
              "evidence": f"the fix removed the test {t['name']}", "level": "medium", "by": "driver", "fix_paths": [],
              "removes": []} for t in ctx.gate.measurer.removed_tests(ctx.top, base, paths)]
    path = os.path.join(ctx.pdir, NAMES[key[:2]])
    doc = read_review(path)
    had = doc["findings"]
    save_json(path, {**doc, "findings": had + notes})
    added = {(*key[:2], len(had) + i): f for i, f in enumerate(notes)}
    _save_findings(ctx, review.round_entries(added, phase_record(ctx).get("findings", []))[1])


def _plan_gap(ctx, steps, found):
    """Ask the findings of steps' plan-gap steps and halt plan-gap: only a plan change can settle a removed contract."""
    keys = list(itertools.chain.from_iterable(s.keys for s in steps if s.action == "plan-gap"))
    _mark(ctx, keys, "asked")
    raise Halt("plan-gap", "\n".join(review.describe(found[k], "asked") for k in keys)).at("fix", steps[0].stage)


def _ladder(ctx, fix):
    """Try the fix, then on as after_fix says: the follow_ups it leads to, [] once committed."""
    stages, at = read_stages(ctx), _FIRST
    while True:
        why, at = _fix_try(ctx, fix, at)
        mark_left(ctx)  # its checks, commit and restore are no edits of the user's
        verdict, what = review.after_fix({**fix, **at}, why, at["high"], stages)
        if verdict == "up" and _same(_fix_pair(ctx, fix, 1, _prompt(ctx, fix, at)), at["pair"]):
            # no step above the top row: decided as after the tries one step up
            verdict, what = review.after_fix({**fix, **at, "tries": 2 * TRIES - 1}, why, at["high"], stages)
        if verdict == "fixed":
            return []
        if verdict == "revise":
            break
        if verdict == "halt":
            raise Halt("fix-failed", what)
        if verdict == "move":
            say(f"fix {fix['stage']}: the fix needs {', '.join(at['outside'])}: each finding goes where covered")
            return review.follow_ups(fix["stage"], what, at["named"])
        up = {"again": at["up"], "up": 1}[verdict] if verdict != "climb" else _rung(ctx, fix, at)
        if up is None:
            break
        say(f"fix {fix['stage']}: {why}; " + {"again": "again on the same pick", "up": "again one step up",
                                              "climb": "up the stage's ladder"}[verdict])
        fix, at = {**fix, "tries": fix["tries"] + 1}, {**at, "up": up}
    return review.follow_ups(fix["stage"], ([], ("revise", what, fix["keys"])), at["named"])


def _prompt(ctx, fix, at):
    """The prompt inputs of the fix's next try, after at."""
    return prompt_inputs(call_inputs(ctx, fix["stage"], "fix", _fix_lines(fix["found"], at)), "fix", fix["stage"])[0]


def _same(pair, other):
    return (pair["model"], pair["effort"]) == (other["model"], other["effort"])


def _rung(ctx, fix, at):
    """The next step up the ladder above the last try at whose pair the stage may try, or None when the ladder is
    used up: a ladder moved fewer steps than asked repeats its last pair."""
    sid, up, below = fix["stage"], at["up"] + 1, at["pair"]
    inputs = _prompt(ctx, fix, at)
    while True:
        pair = _fix_pair(ctx, fix, up, inputs)
        if _same(pair, below):
            return None
        # a pair the stage used up at this revision is passed over, not the end of the ladder
        if gated("can-try", ctx.gate.can_try, sid, pair["model"], pair["effort"])[0]:
            return up
        below, up = pair, up + 1


def _fix_try(ctx, fix, at):
    """One fix build of the stage for its findings, committed, at: its step up and the last try's high findings,
    recorded attempt and failed.patch. (why it failed or '', at with this try's own and its pair); a failed or rejected
    one keeps its diff and is undone."""
    sid, found = fix["stage"], fix["found"]
    extra = _fix_lines(found, at)
    prepared = call_inputs(ctx, sid, "fix", extra)
    pair = _fix_pair(ctx, fix, at["up"], prompt_inputs(prepared, "fix", sid)[0])
    flags = {"fix": True, "role": "fixer", "fix_tests": review.fix_tests(found)}
    res = call(ctx, {**_ask(f"fix-{sid}", "fix", sid, extra, sid), "keep_briefs": True, "flags": flags,
                     "prepared": prepared, **fork_ask(ctx, sid, pair)}, pair)
    pair = res["pair"]
    logged = record_charged(ctx, sid, pair, res, flags)
    report = res["report"] or {}
    stopped = stop_why(report)
    reason = (report["reason"] or {}) if stopped else {}
    decision = reason.get("decision") and review.phase_decision(reason["decision"], read_plan(ctx.plan_dir).plan["decisions"], sid)
    why = (stopped or (res["edited"] and f"edited {', '.join(res['protected'])}")
           or {"accepted": "", "error": res["stderr"]}.get(logged["result"], json.dumps(logged))
           or _commit(ctx, sid))
    keep_handoff(ctx, res, bool(why))
    if not why:
        return "", {**at, "high": [], "pair": pair, "patch": None}
    kept = keep_patch(ctx, res["folder"], changed(ctx)) if logged["result"] in ("accepted", "failed") else None
    if logged["result"] == "accepted":
        gated("reject", ctx.gate.reject, sid, why)
        say(f"stage {sid}: rejected after its checks passed: {why}")
    restore(ctx)
    tried = read_stages(ctx)[sid]["record"].get("attempts", [])[-1:]
    return why, {**at, "tried": tried, "high": [f for f in logged["measured"] if f["level"] == "high"], "pair": pair, "patch": kept,
                 "stopped": bool(stopped), "outside": reason.get("paths", []), "named": decision and {"decision": decision, "why": stopped}}


def _fix_pair(ctx, fix, up, inputs):
    """The pair a fix of the stage with the prompt inputs takes at step up, from the stage's stage_pairs row."""
    sid, pins = fix["stage"], ctx.settings.get("stage_pairs", {})
    steps = {"up": up, **({"pinned": pins[sid]} if sid in pins else {})}
    return stage_pair(ctx, sid, read_stages(ctx)[sid], inputs, steps, fix["found"])


def _fix_lines(found, at):
    """The findings, then why the last try failed and its diff, from at."""
    listed = [f"  - `{f['type']}` at `{f['file']}:{f['line']}`\n    - Evidence: {f['evidence']}\n"
              f"    - Action: {f['action']}" for f in found]
    return ["- Findings:", *listed, *previous_lines(at["high"], at["tried"]),
            *([failed_patch_line(at["patch"])] if at["patch"] else [])]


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
    """The reviser for findings no fix resolved, once per phase: the reopened stage; else noted, waived on NAMED confirmed."""
    verdict, passes = review.after_unfixed(phase_record(ctx), keys)
    if verdict == "noted":
        say(f"fix {sid}: failed, the review was restarted once already: noted")
        return _mark(ctx, keys, "noted")
    listed = "\n".join(lines)
    say(f"stage {sid}: revising for its measured findings")
    word, confirmed = _revise(ctx, sid, listed)
    if word == "unchanged" and named and confirmed is True:
        say(f"fix {sid}: the reviser confirmed {named['decision']}: noted")
        waive([(os.path.join(ctx.pdir, NAMES[k[:2]]), k[2]) for k in keys], named)
        return _mark(ctx, keys, "noted")
    if word == "unchanged":
        raise Halt("practice-unresolved", f"stage {sid}: the reviser changed nothing for:\n{listed}")
    shelve(ctx, passes)
    path = os.path.join(ctx.pdir, "phase.json")
    doc = load_json(path)
    save_json(path, {**doc, "record": {**doc["record"], "review_restarts": 1}})
    return sid


def _revise(ctx, sid, listed):
    """Run the reviser for the stage's listed problem and check the phase: (its word, its decision_confirmed)."""
    problem = f"practice: stage {sid}\n{listed}\n{PRACTICE_CAUSES}"
    ask = _ask("revise", "revise", sid, [f"- Problem: {problem}"], "revise")
    report = _reviser(ctx, ask, route(ctx, "revise", {}, {"work": f"{phase_number(ctx)}:{sid}"}))
    word, line = review.reviser_answer(report)
    if not word:  # an escalate line, or none
        raise Halt("practice-unresolved", f"stage {sid}: the reviser escalated: {line or NO_RESULT}\n{listed}")
    failed = plan_check(ctx)
    if failed:
        raise Halt("revise-failed", failed)
    return word, report.get("decision_confirmed")


def revise(ctx, ask: dict, pair: dict) -> tuple[str | None, str]:
    """The reviser's call for ask on pair as review.reviser_answer gives it; Halt build-error when the call fails."""
    return review.reviser_answer(_reviser(ctx, ask, pair))


def _reviser(ctx, ask, pair):
    """The reviser's report for ask on pair, recorded as ask's what; {result: None} for none."""
    res = call(ctx, ask, pair)
    keep_handoff(ctx, res)
    if res["exit"] not in (0, 8):
        raise Halt("build-error", res["stderr"])
    record_charged(ctx, ask["what"], res["pair"], res, {})
    return res["report"] or {"result": None}


def shelve(ctx, passes) -> None:
    """Put the review files of passes aside and drop their findings entries, so they review the phase again."""
    present = [n for (p, _), n in NAMES.items() if p in passes and os.path.isfile(os.path.join(ctx.pdir, n))]
    if not present:
        return
    # the highest number so far, so a shelving that lacked some file never overwrites an older one
    n = 1 + max((int(m.group(1)) for m in map(REVIEW_FILE.fullmatch, os.listdir(ctx.pdir)) if m), default=0)
    for name in present:
        os.rename(os.path.join(ctx.pdir, name), os.path.join(ctx.pdir, f"{name[:-5]}-{n}.json"))
    _save_findings(ctx, [x for x in phase_record(ctx).get("findings", []) if review.entry_key(x)[0] not in passes])


# ---- finish

def _settle(ctx, args):
    """Note what a practice pass's round 2 left open, as no round 3 follows; ask the rest: {asked, gap}."""
    marks = [x for x in phase_record(ctx).get("findings", []) if x["status"] == "open"]
    again = args.get("again", [])
    _mark(ctx, [review.entry_key(x) for x in marks if review.entry_key(x)[0] in again], "noted")
    ask = [review.entry_key(x) for x in marks if review.entry_key(x)[0] not in again]
    if not ask:
        return {"asked": [], "gap": False}
    _mark(ctx, ask, "asked")
    say(f"review: asked {len(ask)} findings")
    found = [load_json(os.path.join(ctx.pdir, NAMES[(p, rnd)]))["findings"][i] for p, rnd, i in ask]
    return {"asked": [review.describe(f, "asked") for f in found], "gap": any(f["action"] == "plan-gap" for f in found)}


def _finish(ctx, _args):
    gated("finish", ctx.gate.finish, False, ctx.settings["trailers"])
    return {}


# ---- shared

def _ask(label, kind, sid, extra, what):
    return {"label": label, "kind": kind, "sid": sid, "extra": extra, "keep_briefs": False, "what": what,
            "flags": {}}


def _mark(ctx, keys, status):
    """Give the findings at keys a new status in phase.json's record; None, for the fix steps that end here."""
    entries = phase_record(ctx).get("findings", [])
    _save_findings(ctx, [{**x, "status": status} if review.entry_key(x) in keys else x for x in entries])


def _save_findings(ctx, entries):
    path = os.path.join(ctx.pdir, "phase.json")
    save_json(path, set_findings(load_json(path), entries))
