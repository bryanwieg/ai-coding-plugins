import itertools
import json
import os
import re

from pd.data.files import load_json, save_json
from pd.data.plan import planned_names, read_plan, read_review
from pd.data.records import set_findings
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
                                       report_problems, structure_measured, unanswered, waive, write_review)
from pd.services.run_context import (Halt, changed, file_owners, gated, mark_left, phase_number, phase_record,
                                     plan_check, plan_rel, read_stages, restore, review_suite, say, suite_after_fixes)

NAMES = {("conformance", 1): "review.json", ("structure", 1): "review-structure.json",
         ("conformance", 2): "review-r2.json", ("structure", 2): "review-structure-r2.json",
         ("tests", 1): "review-tests.json"}
LABELS = {"structure": "code-reviewer"}  # a pass's call label, when not its review file's name
STAGE_KINDS = ("skeleton", "interfaces", "internals", "tests", "integration", "docs")
REVIEW_FILE = re.compile(r"review(?:-[a-z0-9]+)*-(\d+)\.json")  # a shelved review file and its number
_FIRST = {"up": 0, "high": [], "tried": [], "patch": None, "stopped": False, "outside": [], "named": None}  # a fix's first try


def carry(ctx, action) -> dict:
    """A review gives {found}, a fix {restart}, finish's suite {failed}, its settle {asked, gap} and its finish {}.
    Raises Halt."""
    if action.kind == "review":
        return _review(ctx, action.args["round"], action.args["passes"])
    if action.kind == "fix":
        return _fix(ctx, action.args)
    return {"suite": suite_after_fixes, "settle": _settle, "finish": _finish}[action.args["step"]](ctx, action.args)


def _review(ctx, rnd, passes):
    """{found: {(pass, round, index): finding}}; a pass whose review file is written is not run again."""
    stages = read_stages(ctx)
    names = {p: NAMES[(p, rnd)] for p in passes}
    if "conformance" in names and unanswered(os.path.join(ctx.pdir, names["conformance"]), _new_files(ctx)):
        shelve(ctx, ["conformance"])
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
    """A premium call stopped at its cap reruns once on the standard review pick; standard is then the tool it ran
    on."""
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
    """Why an exit-0 call's review does not stand; empty when it does, and for any other exit."""
    if res["exit"]:
        return ""
    if res["protected"]:
        return f"the call changed {', '.join(res['protected'])}: a review may change nothing"
    path = os.path.join(ctx.pdir, ask["file"])
    return "; ".join(filter(None, (report_problems(path), _answer_problems(ctx, ask["kind"], path))))


def _answer_problems(ctx, kind, path, saved=False):
    return new_file_problems(path, ctx.top, _new_files(ctx), saved) if kind == "conformance" else ""


def _new_files(ctx):
    return new_code_files(ctx.git, phase_record(ctx)["start_commit"], plan_rel(ctx))


def _review_call(ctx, ask, pair):
    """Writes the review file, but not of a call that changed a protected path; a call that failed to run halts."""
    res = call(ctx, ask, pair)
    if not res["exit"] and not res["protected"]:
        keep_handoff(ctx, res)
        write_review(os.path.join(ctx.pdir, ask["file"]), res["report"])
    if res["exit"] not in (0, 8):
        raise Halt("build-error", res["stderr"])
    record_charged(ctx, "review", res["pair"], res, {})
    return res


def _conformance(ctx, stages, steps):
    """(lines, pair); the suite runs first, unless a passing run is reused."""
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
             f"- {suite}", *told, *changed_tests_lines(ctx, base), *nested("New code files", _new_files(ctx), str)]
    pinned = ctx.settings.get("review_pair")
    if pinned:
        return lines, route(ctx, "review", {}, {**steps, "pinned": pinned})
    return lines, route(ctx, "top" if is_top(loads) else "review", {}, steps)


def _practice(ctx, stages, rnd):
    mine, unmeasured = structure_measured(ctx, stages, phase_record(ctx), plan_rel(ctx))
    listed = [finding_line(f) for f in mine]
    return [f"- Round: {rnd}", "- Measured:" + ("" if listed else " none"), *listed,
            "- Not measured: " + (", ".join(unmeasured) or "none")]


def _checked(ctx, key, old):
    """Halts on an invalid file. Only the driver writes `by`, so a conformance file or a new one has none. A fix may
    delete a file, so answers are checked only until the findings are recorded."""
    kind, rnd = key
    name = NAMES[key]
    path = os.path.join(ctx.pdir, name)
    fresh = not _recorded(old, kind, rnd)
    invalid = report_problems(path) or (fresh and _answer_problems(ctx, kind, path, saved=True))
    if invalid:
        raise Halt("review-invalid", invalid)
    findings = read_review(path)["findings"]
    if (kind in ("conformance", "tests") or fresh) and not all(is_test_note(f) for f in findings if "by" in f):
        raise Halt("review-invalid", f"{name} has `by` entries: only the driver writes `by`")
    return findings


def _recorded(old, kind, rnd):
    return any(review.entry_key(x)[:2] == (kind, rnd) for x in old)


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


def _fix(ctx, args):
    """{restart: the stage a finding's revision reopened, or None}. Plans again after each step, as an earlier fix may
    resolve a later stage's measured finding."""
    while True:
        status = {review.entry_key(x): x["status"] for x in phase_record(ctx).get("findings", [])}
        still = {k: f for k, f in args["found"].items() if status.get(k) == "open"}
        stages = read_stages(ctx)
        shown = ({(m["file"], m["kind"])
                  for m in structure_measured(ctx, stages, phase_record(ctx), plan_rel(ctx))[0]}
                 if review.measured(still) else None)
        steps = review.fix_plan(still, stages, None if shown is None else review.still_measured(still, shown),
                                planned_names(ctx.plan_dir), plan_rel(ctx))
        if steps and steps[0].action == "plan-gap":
            _plan_gap(ctx, steps, args["found"])
        restart = _fix_step(ctx, steps[0], args) if steps else None
        if restart or not steps:
            return {"restart": restart}


def _fix_step(ctx, step, args, led=review.AS_PLANNED):
    """led is the (verdict, what, named) the fix before this step gave. Returns the stage the first revision reopened,
    or None."""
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
    added = {(*key[:2], len(had) + i): f for i, f in enumerate(notes)}
    _save_findings(ctx, review.round_entries(added, phase_record(ctx).get("findings", []))[1])


def _plan_gap(ctx, steps, found):
    """Halts plan-gap: only a plan change can settle a removed contract."""
    keys = list(itertools.chain.from_iterable(s.keys for s in steps if s.action == "plan-gap"))
    _mark(ctx, keys, "asked")
    raise Halt("plan-gap", "\n".join(review.describe(found[k], "asked") for k in keys)).at("fix", steps[0].stage)


def _ladder(ctx, fix):
    """The follow-ups the fix leads to, [] once committed."""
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
    return prompt_inputs(call_inputs(ctx, fix["stage"], "fix", _fix_lines(fix["found"], at)), "fix", fix["stage"])[0]


def _same(pair, other):
    return (pair["model"], pair["effort"]) == (other["model"], other["effort"])


def _rung(ctx, fix, at):
    """The next step up at whose pair the stage may try, or None when the ladder is used up: a ladder moved fewer steps
    than asked repeats its last pair."""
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
    """(why it failed or '', at for the next try). A failed or rejected try keeps its diff and is undone."""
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
    sid, pins = fix["stage"], ctx.settings.get("stage_pairs", {})
    steps = {"up": up, **({"pinned": pins[sid]} if sid in pins else {})}
    return stage_pair(ctx, sid, read_stages(ctx)[sid], inputs, steps, fix["found"])


def _fix_lines(found, at):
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
    """The reopened stage; None when the findings are noted instead. named is the plan decision the fixer gave, None
    without one: when the reviser confirms it, the findings are waived."""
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
    """(the reviser's word, its decision_confirmed); halts when it escalates or the plan check fails."""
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
    present = [n for (p, _), n in NAMES.items() if p in passes and os.path.isfile(os.path.join(ctx.pdir, n))]
    if not present:
        return
    # the highest number so far, so a shelving that lacked some file never overwrites an older one
    n = 1 + max((int(m.group(1)) for m in map(REVIEW_FILE.fullmatch, os.listdir(ctx.pdir)) if m), default=0)
    for name in present:
        os.rename(os.path.join(ctx.pdir, name), os.path.join(ctx.pdir, f"{name[:-5]}-{n}.json"))
    _save_findings(ctx, [x for x in phase_record(ctx).get("findings", []) if review.entry_key(x)[0] not in passes])


def _settle(ctx, args):
    """{asked, gap}. What a pass of args' again left open is noted, not asked, as no round 3 follows."""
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


def _ask(label, kind, sid, extra, what):
    return {"label": label, "kind": kind, "sid": sid, "extra": extra, "keep_briefs": False, "what": what,
            "flags": {}}


def _mark(ctx, keys, status):
    """Returns None, for the fix steps that end here."""
    entries = phase_record(ctx).get("findings", [])
    _save_findings(ctx, [{**x, "status": status} if review.entry_key(x) in keys else x for x in entries])


def _save_findings(ctx, entries):
    path = os.path.join(ctx.pdir, "phase.json")
    save_json(path, set_findings(load_json(path), entries))
