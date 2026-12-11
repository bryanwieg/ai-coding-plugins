"""The review, fix and finish actions of the driver, carried out as run-phase.py's review_and_fix and finish did:
review passes and their recorded findings, fixes up the ladder, the reviser for what a fix cannot reach, the suite
and the settling of what is left open."""

import itertools
import json
import os
import re
import sys

from pd.data.files import load_json, save_json
from pd.data.plan import planned_names, read_review
from pd.data.records import set_findings
from pd.data.settings import load_settings
from pd.render.feed import feed_label
from pd.render.inputs import failed_patch_line, previous_lines, prompt_inputs
from pd.rules import review
from pd.rules.driver import NO_RESULT, PRACTICE_CAUSES, build_order, finding_line, stop_why
from pd.rules.load import needs
from pd.rules.routing import is_top
from pd.services.calls import call, fork_ask, keep_handoff, keep_patch, record_charged, route, stage_pair
from pd.services.gate import PRACTICE_KINDS, Declined
from pd.services.inputs import call_inputs
from pd.services.load import dimensions
from pd.services.review_report import report_problems, write_review
from pd.services.run_context import (Halt, changed, gated, phase_record, plan_check, plan_rel, read_stages, restore,
                                     say, utc)

NAMES = {("conformance", 1): "review.json", ("structure", 1): "review-structure.json",
         ("reuse", 1): "review-reuse.json", ("conformance", 2): "review-r2.json",
         ("structure", 2): "review-structure-r2.json", ("reuse", 2): "review-reuse-r2.json"}
STRUCTURE_MEASURED = {"limit", "growth", "split", "dense", "boundary", "lint"}  # the reuse pass gets every other kind
STAGE_KINDS = ("skeleton", "interfaces", "internals", "integration", "docs")
REVIEW_FILE = re.compile(r"review(?:-[a-z0-9]+)*-(\d+)\.json")  # a shelved review file and its number
_FIRST = {"up": 0, "high": [], "patch": None, "stopped": False, "outside": []}  # a fix's first try: no step up, no try before it


def carry(ctx, action) -> dict:
    """Carry out a review, fix or finish action: review {found}, fix {restart}, finish's suite {failed} and settle
    {asked, gap}, its finish {}. Raises Halt."""
    if action.kind == "review":
        return _review(ctx, action.args["round"], action.args["passes"])
    if action.kind == "fix":
        return _fix(ctx, action.args)
    return {"suite": _suite, "settle": _settle, "finish": _finish}[action.args["step"]](ctx, action.args)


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
    fresh = {p: [] if p == "conformance" else _driver_findings(ctx, p, rulings[p]) for p in names
             if not _recorded(old, p, rnd)}
    # a shelved pass's removed-test notes come back after its other findings
    loaded = {p: fs + fresh[p] + _carried(ctx, names[p], fs) if p in fresh else fs for p, fs in reviewed.items()}
    found = {}
    for p, fs in loaded.items():
        found.update({(p, rnd, i): f for i, f in enumerate(fs)})
    say(f"review round {rnd}: {len(found)} findings")
    for p in (p for p in names if loaded[p] is not reviewed[p]):
        path = os.path.join(ctx.pdir, names[p])
        save_json(path, {**load_json(path), "findings": loaded[p]})
    _save_findings(ctx, review.round_entries(found, old)[1])
    return {"found": found}


def _pass(ctx, stages, kind, rnd, standard=False):
    """One review pass, whose report the driver writes as its review file; a premium one stopped at its cap reruns once on the standard
    review pick. The reuse pass and a practice round 2 call no model: the file has no findings, _review adds the
    driver's."""
    name = NAMES[(kind, rnd)]
    path = os.path.join(ctx.pdir, name)
    if kind == "reuse" or (kind != "conformance" and rnd == 2):
        save_json(path, {"findings": [], "verdict": "ready"})
        return None
    lines, routed = (_conformance(ctx, stages) if kind == "conformance"
                     else _practice(ctx, stages, (kind, rnd)))
    pair = route(ctx, "review", {}, {}) if standard else routed
    # the conformance file's label stays "review", by which handoffs find a phase's review
    ask = _ask(name[:-5], kind, None, lines, "review")
    res = _review_call(ctx, ask, pair)
    invalid = "" if res["exit"] else report_problems(path)
    if invalid:
        say(f"{name[:-5]}: invalid report; again, told its problems")
        os.remove(path)
        res = _review_call(ctx, {**ask, "extra": [*lines, f"- The last report's problems: {invalid}"]}, pair)
        again = "" if res["exit"] else report_problems(path)
        if again:
            raise Halt("review-invalid", again)
    if res["exit"] == 8 and pair["premium"] and not standard:
        say(f"{name[:-5]}: the premium call reached its cost cap; again on the standard review pick")
        return _pass(ctx, stages, kind, rnd, True)
    if res["exit"] == 8:
        raise Halt("review-capped", f"the {name[:-5]} call reached its cost cap")
    return None


def _review_call(ctx, ask, pair):
    """One review call, charged: its result, its review file written from an exit-0 report; a call that failed to run
    halts."""
    res = call(ctx, ask, pair)
    keep_handoff(ctx, res)
    if not res["exit"]:
        write_review(os.path.join(ctx.pdir, ask["label"] + ".json"), res["report"])  # a pass's label names its file
    if res["exit"] not in (0, 8):
        raise Halt("build-error", res["stderr"])
    record_charged(ctx, "review", pair, res, {})
    return res


def _conformance(ctx, stages):
    """(lines, pair) of the conformance pass: the suite runs (or is reused) first; review, or top for the hardest."""
    suite = _review_suite(ctx) if ctx.settings["suite"] else "Suite: none"
    unchecked = [sid for sid, s in stages.items() if not s["brief"]["checks"]]
    named = set("+".join(s["brief"].get("kind") or "" for s in stages.values()).split("+"))
    base = phase_record(ctx)["start_commit"]
    loads = [needs(dimensions(s["brief"], ctx.git, base)) for s in stages.values()]
    lines = ["- Stages with no check commands, which only this review checks: " + (", ".join(unchecked) or "none"),
             "- Stage kinds in this phase: " + (", ".join(k for k in STAGE_KINDS if k in named) or "none"),
             f"- {suite}"]
    pinned = ctx.settings.get("review_pair")
    if pinned:
        return lines, route(ctx, "review", {}, {"pinned": pinned})
    return lines, route(ctx, "top" if is_top(loads) else "review", {}, {})


def _practice(ctx, stages, key):
    """(lines, pair) of a practice pass, key its (kind, round), on the pass pair."""
    kind, rnd = key
    mine, unmeasured = _measure(ctx, stages, kind)
    listed = [finding_line(f) for f in mine]
    lines = [f"- Round: {rnd}", "- Measured:" + ("" if listed else " none"), *listed,
             "- Not measured: " + (", ".join(unmeasured) or "none")]
    return lines, route(ctx, "pass", {}, {})


def _measure(ctx, stages, kind):
    """(findings of practice pass kind, paths not measured): the phase's brief files measured from its start."""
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
    return ([f for f in result["findings"] if (f["kind"] in STRUCTURE_MEASURED) == (kind == "structure")],
            result["not_measured"])


def _checked(ctx, key, old):
    """The findings of the pass key, its (kind, round), checked; only the driver writes `by`, so a conformance file
    or a new one has none."""
    kind, rnd = key
    name = NAMES[key]
    path = os.path.join(ctx.pdir, name)
    invalid = report_problems(path)
    if invalid:
        raise Halt("review-invalid", invalid)
    findings = read_review(path)["findings"]
    if (kind == "conformance" or not _recorded(old, kind, rnd)) and not all(_test_note(f) for f in findings if "by" in f):
        raise Halt("review-invalid", f"{name} has `by` entries: only the driver writes `by`")
    return findings


def _recorded(old, kind, rnd):
    return any(review.entry_key(x)[:2] == (kind, rnd) for x in old)


def _test_note(f):
    return f.get("by") == "driver" and (f["type"], f["action"], f.get("level")) == ("test", "note", "medium")


def _carried(ctx, name, fs):
    """The removed-test notes of the review file name's shelved copies, once each, that fs lacks."""
    shelved = re.compile(re.escape(name[:-5]) + r"-\d+\.json")
    found = itertools.chain.from_iterable(load_json(os.path.join(ctx.pdir, n))["findings"]
                                          for n in sorted(os.listdir(ctx.pdir)) if shelved.fullmatch(n))
    notes = {json.dumps(f, sort_keys=True): f for f in found if _test_note(f)}
    return [f for f in notes.values() if f not in fs]


def _driver_findings(ctx, kind, reviewed):
    """The pass's measured findings as review findings by the decision table, ordered by file, line and kind; a
    reviewed mismeasured or plan-gap entry drops one, a brief's provides drops an unreferenced one."""
    stages = read_stages(ctx)
    wrong = {(f["file"], f["line"], f.get("kind")) for f in reviewed if f["action"] in ("mismeasured", "plan-gap")}
    provides = itertools.chain.from_iterable(s["brief"]["provides"] for s in stages.values())
    provided = {p["name"] for p in provides}
    # several stages may edit the path: the last of them in build order built it as it is now
    later = list(reversed(build_order(stages)))
    kept = [m for m in _measure(ctx, stages, kind)[0] if (m["file"], m["line"], m["kind"]) not in wrong
            and not (m["kind"] == "unreferenced" and m["name"] in provided)]
    types = {}
    for t, ks in PRACTICE_KINDS.items():
        types.update(dict.fromkeys(ks, t))
    owner = {}
    for sid in later:
        for f in stages[sid]["brief"]["files"]:
            owner.setdefault(f["path"], sid)
    made = [{"type": types[m["kind"]], "severity": "blocking" if m["level"] == "high" else "should-fix",
             "stage": owner.get(m["file"], "phase"),
             "file": m["file"], "line": m["line"], "action": _table_action(m), "kind": m["kind"], "level": m["level"],
             "evidence": f"{m['level']} {m['kind']} {m['name']} {m['metric']} {m['value']}/{m['limit']}: {m['detail']}",
             "fix_paths": [m["file"]], "removes": [m["name"]] if m["kind"] == "unreferenced" else [], "by": "driver"}
            for m in kept]
    return sorted(made, key=lambda f: (f["file"], f["line"], f["kind"]))


def _table_action(m):
    """The decision table's action: high, medium, growth and low on edited code are fixed."""
    if m["kind"] == "unreferenced":
        return "remove"
    return "note" if m["level"] == "low" and m["kind"] != "growth" and not m["edited"] else "fix"


# ---- fix

def _fix(ctx, args):
    """Carry out the fix plan of args' round and found a step at a time, planning again after each, as an earlier fix
    may resolve a later stage's measured finding: {restart: the stage a finding's revision reopened, or None}."""
    while True:
        status = {review.entry_key(x): x["status"] for x in phase_record(ctx).get("findings", [])}
        still = {k: f for k, f in args["found"].items() if status.get(k) == "open"}
        stages = read_stages(ctx)
        shown = ({(m["file"], m["kind"]) for m in itertools.chain.from_iterable(
            _measure(ctx, stages, p)[0] for p in ("structure", "reuse"))} if review.measured(still) else None)
        steps = review.fix_plan(still, stages, None if shown is None else review.still_measured(still, shown),
                                planned_names(ctx.plan_dir), plan_rel(ctx))
        if steps and steps[0].action == "plan-gap":
            _plan_gap(ctx, steps, args["found"])
        restart = _fix_step(ctx, steps[0], args) if steps else None
        if restart or not steps:
            return {"restart": restart}


def _fix_step(ctx, step, args):
    """One step of the fix plan of args' round and found; the stage a revision reopened, or None."""
    sid, keys, found, rnd = step.stage, step.keys, args["found"], args["round"]
    named = ", ".join(f"{p} {i}" for p, _, i in keys)
    if step.action == "fixed":
        _mark(ctx, keys, "fixed")
        say(f"fix {sid}: findings {named} no longer measured")
        return None
    try:
        if step.action == "revise":
            return _unfixed(ctx, sid, keys, [f"{review.describe(found[k], 'open')}; fix_paths: "
                                             f"{', '.join(found[k]['fix_paths'])}" for k in keys])
        say(f"fix {sid}: findings {named}")
        # a moved finding is fixed on the stage owning its fix_paths, and is not moved again
        base = ctx.git.head()
        lines = _ladder(ctx, {"stage": sid, "found": [{**found[k], "stage": sid} for k in keys], "tries": 0,
                              "routed": rnd == 1, "moved": step.action == "move"})
        if lines:
            return _unfixed(ctx, sid, keys, lines)
        _note_removed(ctx, keys[0], base)
        return _mark(ctx, keys, "fixed")
    except Halt as h:
        restore(ctx)  # a rerun starts from a clean tree
        if review.fix_halt(rnd, h.reason) == "halt":
            raise Halt(h.reason, h.detail).at("fix", sid) from None
        say(f"fix {sid}: failed in round 2, noted")
        return _mark(ctx, keys, "noted")  # round 2 is the last: its failed fix is only reported


def _note_removed(ctx, key, base):
    """Note each test the committed fix removed from its outside test files in key's pass and round, never measured."""
    head, stages = ctx.git.head(), read_stages(ctx)
    # a stage's record holds its last commit, short
    sid = next((s for s, x in stages.items() if x["record"].get("commit") and head.startswith(x["record"]["commit"])),
               None)
    paths = stages[sid]["record"]["attempts"][-1].get("tests_outside", []) if sid else []
    notes = [{"type": "test", "severity": "should-fix", "stage": sid, "file": t["file"], "line": 0, "action": "note",
              "evidence": f"the fix removed the test {t['name']}", "level": "medium", "by": "driver", "fix_paths": [],
              "removes": []} for t in ctx.gate.measurer.removed_tests(ctx.top, base, paths)]
    path = os.path.join(ctx.pdir, NAMES[key[:2]])
    had = read_review(path)["findings"]
    save_json(path, {**load_json(path), "findings": had + notes})
    added = {(*key[:2], len(had) + i): f for i, f in enumerate(notes)}
    _save_findings(ctx, review.round_entries(added, phase_record(ctx).get("findings", []))[1])


def _plan_gap(ctx, steps, found):
    """Ask the findings of steps' plan-gap steps and halt plan-gap: only a plan change can settle a removed contract."""
    keys = list(itertools.chain.from_iterable(s.keys for s in steps if s.action == "plan-gap"))
    _mark(ctx, keys, "asked")
    raise Halt("plan-gap", "\n".join(review.describe(found[k], "asked") for k in keys)).at("fix", steps[0].stage)


def _ladder(ctx, fix):
    """Try the fix, then on as after_fix says: None when committed, else the problem lines for the reviser."""
    stages, at = read_stages(ctx), _FIRST
    while True:
        why, at = _fix_try(ctx, fix, at)
        verdict, what = review.after_fix({**fix, "stopped": at["stopped"], "outside": at["outside"]}, why, at["high"], stages)
        if verdict in ("fixed", "revise"):
            return what
        if verdict == "halt":
            raise Halt("fix-failed", what)
        if verdict == "move":
            say(f"fix {fix['stage']}: the fix needs {', '.join(at['outside'])}, which {what['stage']} "
                "owns: fixing there")
            fix, at = what, _FIRST
            continue
        up = 1 if verdict == "up" else _rung(ctx, fix, at)
        if up is None:
            return what
        say(f"fix {fix['stage']}: {why}; " + ("again one step up" if verdict == "up" else "up the stage's ladder"))
        fix, at = {**fix, "tries": fix["tries"] + 1}, {**at, "up": up}


def _rung(ctx, fix, at):
    """The next step up the ladder above the last try at whose pair the stage may try, or None when the ladder is
    used up: a ladder moved fewer steps than asked repeats its last pair."""
    sid, up, below = fix["stage"], at["up"] + 1, at["pair"]
    record = call_inputs(ctx, sid, "fix", _fix_lines(fix["found"], at["high"], at["patch"]))
    inputs = prompt_inputs(record, "fix", sid)[0]
    while True:
        pair = _fix_pair(ctx, fix, up, inputs)
        if (pair["model"], pair["effort"]) == (below["model"], below["effort"]):
            return None
        # a pair the stage's build already took at this revision is passed over, not the end of the ladder
        if gated("can-try", ctx.gate.can_try, sid, pair["model"], pair["effort"])[0]:
            return up
        below, up = pair, up + 1


def _fix_try(ctx, fix, at):
    """One fix build of the stage for its findings, committed, at: its step up and the last try's high findings and
    failed.patch. (why it failed or '', at with this try's high findings, pair and failed.patch or None); a failed or
    rejected one keeps its diff and is undone."""
    sid, found = fix["stage"], fix["found"]
    extra = _fix_lines(found, at["high"], at["patch"])
    prepared = call_inputs(ctx, sid, "fix", extra)
    pair = _fix_pair(ctx, fix, at["up"], prompt_inputs(prepared, "fix", sid)[0])
    flags = {"fix": True, "fix_tests": review.fix_tests(found)}
    res = call(ctx, {**_ask(f"fix-{sid}", "fix", sid, extra, sid), "keep_briefs": True, "flags": flags,
                     "prepared": prepared, **fork_ask(ctx, sid, pair)}, pair)
    logged = record_charged(ctx, sid, pair, res, flags)
    report = res["report"] or {}
    stopped = stop_why(report)
    why = (stopped or (res["edited"] and "edited the plan")
           or {"accepted": "", "error": res["stderr"]}.get(logged["result"], json.dumps(logged))
           or _commit(ctx, sid))
    keep_handoff(ctx, res, bool(why))
    if not why:
        return "", {**at, "high": [], "pair": pair, "patch": None}
    kept = keep_patch(ctx, res["folder"], changed(ctx)) if logged["result"] in ("accepted", "failed") else None
    if logged["result"] == "accepted":
        gated("reject", ctx.gate.reject, sid, why)
        say(f"stage {sid}: rejected: {why}")
    restore(ctx)
    return why, {**at, "high": [f for f in logged["measured"] if f["level"] == "high"], "pair": pair, "patch": kept,
                 "stopped": bool(stopped), "outside": (report["reason"] or {}).get("paths", []) if stopped else []}


def _fix_pair(ctx, fix, up, inputs):
    """The pair a fix of the stage with the prompt inputs takes at step up, from the stage's stage_pairs row."""
    sid, pins = fix["stage"], ctx.settings.get("stage_pairs", {})
    steps = {"up": up, **({"pinned": pins[sid]} if sid in pins else {})}
    return stage_pair(ctx, read_stages(ctx)[sid]["brief"], inputs, steps, fix["found"])


def _fix_lines(found, high, patch):
    listed = [f"  - `{f['type']}` at `{f['file']}:{f['line']}`\n    - Evidence: {f['evidence']}\n"
              f"    - Action: {f['action']}" for f in found]
    return ["- Findings:", *listed, *previous_lines(high), *([failed_patch_line(patch)] if patch else [])]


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


def _unfixed(ctx, sid, keys, lines):
    """The reviser for findings no fix resolved, once per phase: the reopened stage; after that they are noted."""
    verdict, passes = review.after_unfixed(phase_record(ctx), keys)
    if verdict == "noted":
        say(f"fix {sid}: failed, the review was restarted once already: noted")
        return _mark(ctx, keys, "noted")
    listed = "\n".join(lines)
    say(f"stage {sid}: revising for its measured findings")
    if _revise(ctx, sid, listed) == "unchanged":
        raise Halt("practice-unresolved", f"stage {sid}: the reviser changed nothing for:\n{listed}")
    shelve(ctx, passes)
    path = os.path.join(ctx.pdir, "phase.json")
    doc = load_json(path)
    save_json(path, {**doc, "record": {**doc["record"], "review_restarts": 1}})
    return sid


def _revise(ctx, sid, listed):
    """Run the reviser for the stage's listed problem and check the phase: 'revised' or 'unchanged'."""
    problem = f"practice: stage {sid}\n{listed}\n{PRACTICE_CAUSES}"
    ask = _ask("revise", "revise", sid, [f"- Problem: {problem}"], "revise")
    word, line = revise(ctx, ask, route(ctx, "revise", {}, {}))
    if not word:  # an escalate line, or none
        raise Halt("practice-unresolved", f"stage {sid}: the reviser escalated: {line or NO_RESULT}\n{listed}")
    failed = plan_check(ctx)
    if failed:
        raise Halt("revise-failed", failed)
    return word


def revise(ctx, ask: dict, pair: dict) -> tuple[str | None, str]:
    """The reviser's call for ask on pair, recorded as ask's what: ('revised' or 'unchanged', or None for an
    escalation or no result; the text an escalation's halt shows). Raises Halt build-error when the call fails."""
    res = call(ctx, ask, pair)
    keep_handoff(ctx, res)
    if res["exit"] not in (0, 8):
        raise Halt("build-error", res["stderr"])
    record_charged(ctx, ask["what"], pair, res, {})
    report = res["report"] or {"result": None}
    if report["result"] == "escalate":
        return None, f"escalate: {report['level']}: {(report['reason'] or {}).get('why')}"
    return report["result"], report["result"] or ""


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

def _suite(ctx, _args):
    """The suite after the fixes, unless a passing run on HEAD is reused: {failed: its result, or None}."""
    if review.suite_reused(phase_record(ctx).get("suite", []), ctx.git.head()):
        return {"failed": None}
    say("suite: after fixes")
    entry, lines = _run_suite(ctx, "fixes")
    return {"failed": _suite_result(entry, lines) if entry["exit"] else None}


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


def _review_suite(ctx):
    """The suite's result for the review: a passing run on this commit is reused, otherwise the suite runs."""
    entry = review.suite_reused(phase_record(ctx).get("suite", []), ctx.git.head())
    if entry:
        say("suite: reused")
        return _suite_result(entry, [])
    return _suite_result(*_run_suite(ctx, "review"))


def _run_suite(ctx, when):
    """Run build.json's suite from the repository root and record it: (its entry, the last 60 lines of its output)."""
    label = feed_label("suite")
    print(f"{label} $ {ctx.settings['suite']}", file=sys.stderr, flush=True)
    started, begun = utc(ctx.clock.now()), ctx.clock.monotonic()
    proc, lines = ctx.runner.spawn(["sh", "-c", ctx.settings["suite"]], ctx.top, None, None), []
    for line in (x.rstrip("\r\n") for x in proc.lines(60.0) if x is not None):
        print(f"{label} {line}", file=sys.stderr, flush=True)
        lines = [*lines[-59:], line]
    code = proc.wait()
    print(f"{label} exit {code}", file=sys.stderr, flush=True)
    entry = {"started": started, "seconds": round(ctx.clock.monotonic() - begun), "exit": code,
             "head": ctx.git.head(), "when": when}
    path = os.path.join(ctx.pdir, "phase.json")
    doc = load_json(path)
    save_json(path, {**doc, "record": {**doc["record"], "suite": [*doc["record"].get("suite", []), entry]}})
    say("suite: " + ("passed" if not code else f"failed, exit {code}"))
    return entry, lines


def _suite_result(entry, lines):
    if not entry["exit"]:
        return f"Suite: passed in {entry['seconds']}s"
    return "\n".join([f"Suite: failed, exit {entry['exit']}; the end of its output:", "", "```", *lines, "```"])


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
