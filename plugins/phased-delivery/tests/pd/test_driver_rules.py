import pytest

from pd.rules.driver import NEXT, PRACTICE_CAUSES, Action, State, call_verdict, next_action


def att(result, revision=1, commit=None, why="w", measured=()):
    return {"result": result, "revision": revision, "commit": commit, "why": why, "fix": False,
            "measured": list(measured)}


def stage(order="first", attempts=(), commit=None, revision=1, **brief):
    return {"brief": {"revision": revision, "order": order, "goal": "g", "files": [{"path": "src/a.py"}], **brief},
            "record": {"attempts": list(attempts), **({"commit": commit} if commit else {})}}


DONE = stage(attempts=[att("accepted", commit="c1")], commit="c1")
TWO = {"01.1": DONE, "01.2": stage("after 01.1")}
HIGH = {"level": "high", "kind": "limit", "file": "src/a.py", "line": 3, "name": "f", "metric": "statements",
        "value": 30, "limit": 25, "detail": "was 20", "edited": True}
BOUNDARY = {**HIGH, "kind": "boundary", "metric": "private_name", "value": 1, "limit": 0}
LISTED = "  - high limit src/a.py:3 f statements 30/25: was 20; base: was 20"




def outline(order="first"):
    """A stage file holding an outline only: the brief without its goal."""
    return {**stage(order), "brief": {k: v for k, v in stage(order)["brief"].items() if k != "goal"}}


FULL = stage()
OUTLINES = {"01.1": outline(), "01.2": outline("after 01.1")}
PROBLEM = {"file": "src/a.py", "where": "01.1", "kind": "brief", "msg": "no goal"}


def state(stages=TWO, last=None, suite="", assumptions=(), notes=(), **record):
    phase = {"brief": {"assumptions": list(assumptions), "notes": list(notes)}, "record": record}
    return State(phase, stages, last, {"suite": suite}, "2026-12-04T00:00:00Z")


def did(kind, sid=None, run=None, **outcome):
    """last: an action of kind on sid carried out, with what it found."""
    return {"kind": kind, "stage": sid, "run": run or {}, **outcome}


def halted(reason, step, sid=None, detail=None):
    return ("halt", sid, {"reason": reason, "step": step, "next": NEXT[reason],
                          **({"detail": detail} if detail is not None else {})})


GATED = {"fix": False, "down": 0, "call": {"report": {"result": "done", "reason": None}, "edited": False,
                                          "stderr": "signed out"}}
STOPPED = {**GATED, "call": {**GATED["call"], "report": {"result": "stopped", "reason": {
    "needs": "a new brief", "paths": [], "why": "the brief is wrong"}}}}
UNREASONED = {**GATED, "call": {**GATED["call"], "report": {"result": "stopped", "reason": None}}}
EDITED = {**GATED, "call": {**GATED["call"], "edited": True}}
ATTEMPT = {"measured": [], "outside": ["x.py"]}
ROUND1 = {("conformance", 1, 0): {}, ("structure", 1, 0): {}}

STEPS = [  # old test, state, (kind, stage, the args expected among the action's)
    ("rerun_of_built_phase", state(built=True), ("finish", None, {"step": "report"})),
    ("resume_after_halt: the halt cleared", state(halt={"reason": "build-error"}),
     ("prepare", None, {"step": "start", "clear_halt": True})),
    ("resume_after_halt: an attempted phase resumes its build", state(last=did("prepare", step="start")),
     ("build", "01.2", {"fix": False, "up": 0, "down": 0, "shelve": True})),
    ("prepare_only_when_unresolved: checked", state({"01.1": stage()}, did("prepare", step="start")),
     ("prepare", None, {"step": "check", "fresh": True})),
    ("prepare_only_when_unresolved: prepared before, checked only",
     state({"01.1": stage()}, did("prepare", step="start"), runs=[{"stage": "prepare", "exit": 0}]),
     ("prepare", None, {"step": "check", "fresh": False})),
    ("prepare_only_when_unresolved: skipped", state({"01.1": stage()}, did("prepare", step="check", fresh=True)),
     ("build", "01.1", {"say": "prepare: skipped (nothing unresolved)"})),
    ("prepare_only_when_unresolved: plan-check failed",
     state({"01.1": stage()}, did("prepare", step="check", fresh=True, plan_check="E1")),
     ("revise", None, {"what": "prepare", "problem": "none", "say": "prepare: plan-check failed"})),
    ("prepare_only_when_unresolved: an open assumption",
     state({"01.1": stage()}, did("prepare", step="check", fresh=True), assumptions=[{"status": "open"}]),
     ("revise", None, {"say": "prepare: an open assumption"})),
    ("prepare_only_when_unresolved: a build-time note",
     state({"01.1": stage()}, did("prepare", step="check", fresh=True), notes=["at build: look"]),
     ("revise", None, {"say": "prepare: a build-time review note"})),
    ("prepare_only_when_unresolved: the plan fails once prepared",
     state({"01.1": stage()}, did("prepare", step="check", fresh=False, plan_check="E1")),
     halted("revise-failed", "prepare", detail="E1")),
    ("models-stale", state({"01.1": stage()}, did("prepare", step="check", fresh=True, models_stale="stale")),
     halted("models-stale", "prepare", detail="stale")),
    ("stalled_prepare_runs_again", state({"01.1": stage()}, did("prepare", step="start"),
                                         runs=[{"stage": "prepare", "exit": 7}] * 2),
     ("prepare", None, {"step": "check", "fresh": True})),
    ("background_stalled_prepare_runs_again", state({"01.1": stage()}, did("prepare", step="start"),
                                                    runs=[{"stage": "prepare", "exit": 10}]),
     ("prepare", None, {"step": "check", "fresh": True})),
    ("prepare escalated", state(last=did("revise", what="prepare", word=None, line="Result: escalate: x")),
     halted("escalated", "prepare", detail="Result: escalate: x")),
    ("prepare revised", state(last=did("revise", what="prepare", word="revised")), ("build", "01.2", {})),
    ("builds_in_order", state({"01.1": DONE, "01.2": stage("after 01.3"), "01.3": stage("after 01.1")},
                              did("commit", "01.1")), ("build", "01.3", {})),
    ("a reopened stage builds as a fix", state({"01.1": stage(commit="c1", revision=2,
                                                           attempts=[att("accepted", commit="c1")])},
                                               did("commit", "00.1")), ("build", "01.1", {"fix": True})),
    ("session only", state({"01.1": stage(session_only=True)}, did("commit", "00.1")),
     halted("session-only", "build", "01.1")),
    ("a build is gated", state(last=did("build", "01.2", **GATED)), ("gate", "01.2", {"op": "record", **GATED})),
    ("halt_history: a halt is reported at its step", state(last=did("build", "01.2", halt={
        "reason": "build-error", "detail": "signed out"})), halted("build-error", "build", "01.2", "signed out")),
    ("the gate's build-error", state(last=did("gate", "01.2", op="record", code=4, **GATED)),
     halted("build-error", "build", "01.2", "signed out")),
    ("accepted, committed", state(last=did("gate", "01.2", op="record", code=0, **GATED)), ("commit", "01.2", {})),
    ("failed check: built again, its outside restored",
     state({"01.1": DONE, "01.2": stage(attempts=[att("failed")])}, did("gate", "01.2", op="record", code=1,
                                                                         attempt=ATTEMPT, **GATED)),
     ("build", "01.2", {"up": 1, "restore": ["x.py"]})),
    ("refused_commit_rejects_attempt", state(last=did("commit", "01.2", refused="no changed files")),
     ("gate", "01.2", {"op": "reject", "why": "commit: no changed files",
                       "then": Action("halt", "01.2", {"reason": "build-error", "detail": "commit: no changed files",
                                                       "step": "build", "next": NEXT["build-error"]})})),
    ("refused_commit_rejects_attempt: then halted", state(last=did("gate", "01.2", op="reject", then=Action(
        "halt", "01.2", {"reason": "build-error"}))), ("halt", "01.2", {"reason": "build-error"})),
    ("builder stopped: the reason names its report",
     state(last=did("gate", "01.2", op="record", code=0, attempt=ATTEMPT,
                    **{**STOPPED, "call": {**STOPPED["call"], "folder": "w/03-build"}})),
     ("gate", "01.2", {"op": "reject", "why": "the brief is wrong (the builder's report: `w/03-build/report.md`)"})),
    ("builder stopped without a reason", state(last=did("gate", "01.2", op="record", code=0, attempt=ATTEMPT,
                                                        **UNREASONED)),
     ("gate", "01.2", {"op": "reject", "why": "the builder stopped"})),
    ("edited the plan: rejected, then built again", state(last=did("gate", "01.2", op="record", code=0, **EDITED)),
     ("gate", "01.2", {"op": "reject", "why": "edited the plan", "then": None})),
    ("rejected, built again", state(last=did("gate", "01.2", op="reject", then=None)), ("build", "01.2", {})),
    ("builder stopped: rejected, then revised", state(last=did("gate", "01.2", op="record", code=0, attempt=ATTEMPT,
                                                               **STOPPED)),
     ("gate", "01.2", {"op": "reject", "why": "the brief is wrong", "then": Action("revise", "01.2", {
         "what": "revise", "problem": "stage 01.2: the brief is wrong", "unchanged": "builder-stopped",
         "why": "the brief is wrong", "clean": True, "say": "stage 01.2: revising: the brief is wrong",
         "run": {}})})),
    ("budget_stop_goes_to_reviser", state(last=did("gate", "01.2", op="record", code=3, attempt=ATTEMPT, **GATED)),
     ("revise", "01.2", {"unchanged": None, "why": "its build reached its budget"})),
    ("budget_stop_goes_to_reviser: unchanged goes down the ladder",
     state(last=did("revise", "01.2", word="unchanged", unchanged=None, why="its build reached its budget")),
     ("build", "01.2", {})),
    ("a second budget stop goes down the ladder", state({"01.1": DONE, "01.2": stage(attempts=[att("stopped")])},
                                                        did("gate", "01.2", op="record", code=3, attempt=ATTEMPT,
                                                            **{**GATED, "down": 1})),
     ("build", "01.2", {"down": 1, "restore": ["x.py"]})),
    ("failed and reached the budget", state({"01.1": DONE, "01.2": stage(attempts=[att("failed"), att("stopped")])},
                                            did("commit", "01.1")),
     ("revise", "01.2", {"unchanged": "revise-capped", "why": "its builds both failed and reached their budget"})),
    ("revise_then_halt: the ladder used up", state({"01.1": DONE, "01.2": stage(attempts=[att("failed", why="w1")])},
                                                   did("build", "01.2", tried_out=True)),
     ("revise", "01.2", {"unchanged": "revise-capped",
                         "why": "every model pair of its ladder was tried; the last attempt: w1"})),
    ("revise_then_halt: revised, counted", state(last=did("revise", "01.2", word="revised")),
     ("build", "01.2", {"run": {"revised": {"01.2": 1}}})),
    ("revise_then_halt: the third failure halts",
     state({"01.1": DONE, "01.2": stage(attempts=[att("failed", why="w1")])},
           did("build", "01.2", {"revised": {"01.2": 2}}, tried_out=True)),
     halted("revise-capped", "build", "01.2", "stage 01.2 was revised 2 times for failures in this run; then: "
                                              "every model pair of its ladder was tried; the last attempt: w1")),
    ("revise unchanged halts its reason", state(last=did("revise", "01.2", word="unchanged",
                                                         unchanged="builder-stopped", why="wrong")),
     halted("builder-stopped", "build", "01.2", "wrong")),
    ("a revised plan failing its check", state(last=did("revise", "01.2", word="revised", plan_check="E2")),
     halted("revise-failed", "build", "01.2", "E2")),
    ("measured twice on a size kind: practice", state({"01.1": DONE, "01.2": stage(
        attempts=[att("failed", measured=[HIGH])] * 2)}, did("commit", "01.1")),
     ("revise", "01.2", {"practice": True, "premium": False, "listed": LISTED,
                         "problem": f"practice: stage 01.2\n{LISTED}\n{PRACTICE_CAUSES}"})),
    ("a private name of another module: practice on the first failure", state({"01.1": DONE, "01.2": stage(
        attempts=[att("failed", measured=[BOUNDARY])])}, did("commit", "01.1")),
     ("revise", "01.2", {"practice": True, "premium": False})),
    ("practice on the second revision takes the premium pair", state({"01.1": DONE, "01.2": stage(
        attempts=[att("failed", measured=[HIGH])] * 2)}, did("commit", "01.1", {"practiced": {"01.2": 1}})),
     ("revise", "01.2", {"practice": True, "premium": True})),
    ("practice unchanged", state(last=did("revise", "01.2", word="unchanged", practice=True, listed=LISTED)),
     halted("practice-unresolved", "build", "01.2", f"stage 01.2: the reviser changed nothing for:\n{LISTED}")),
    ("practice escalated", state(last=did("revise", "01.2", word=None, practice=True, listed=LISTED, line="L")),
     halted("practice-unresolved", "build", "01.2", f"stage 01.2: the reviser escalated: L\n{LISTED}")),
    ("all built: tests", state({"01.1": DONE}, did("commit", "01.1")), ("tests", None, {"step": "write"})),
    ("write carried: review", state({"01.1": DONE}, did("tests", step="write"), tests={"done": ["write"]}),
     ("tests", None, {"step": "review"})),
    ("review carried: run", state({"01.1": DONE}, did("tests", step="review"), tests={"done": ["write", "review"]}),
     ("tests", None, {"step": "run"})),
    ("test_review false: write carried, review",
     State({"brief": {"assumptions": [], "notes": []}, "record": {"tests": {"done": ["write"]}}}, {"01.1": DONE},
           did("tests", step="write"), {"suite": "", "test_review": False}, "2026-12-04T00:00:00Z"),
     ("tests", None, {"step": "review"})),
    ("all built, tests done: review",
     state({"01.1": DONE}, did("tests", step="run"), tests={"done": ["write", "review", "run"]}),
     ("review", None, {"round": 1, "passes": ["conformance", "structure", "reuse", "tests"]})),
    ("test_review false, tests done: review",
     State({"brief": {"assumptions": [], "notes": []}, "record": {"tests": {"done": ["write", "run"]}}}, {"01.1": DONE},
           did("tests", step="run"), {"suite": "", "test_review": False}, "2026-12-04T00:00:00Z"),
     ("review", None, {"round": 1, "passes": ["conformance", "structure", "reuse", "tests"]})),
    ("a halt in the tests step", state({"01.1": DONE}, did("tests", step="write", halt={"reason": "build-error",
                                                                                          "detail": "d"})),
     halted("build-error", "tests", None, "d")),
    ("review findings fixed", state(last=did("review", round=1, found=ROUND1)),
     ("fix", None, {"round": 1, "found": ROUND1})),
    ("a practice pass with findings reviews again", state(last=did("fix", round=1, found=ROUND1)),
     ("review", None, {"round": 2, "passes": ["structure"], "run": {"again": ["structure"]}})),
    ("a restart rebuilds the reopened stage", state({"01.1": stage(commit="c1", revision=2, attempts=[
        att("accepted", commit="c1")])}, did("fix", round=1, found=ROUND1, restart="01.1")),
     ("build", "01.1", {"shelve": False, "run": {"restarted": "01.1", "practiced": {"01.1": 1}}})),
    ("suite_failing_after_fixes_halts: the suite after fixes",
     state(last=did("fix", round=2, found={}, run={"again": ["structure"]}), suite="pytest"),
     ("finish", None, {"step": "suite"})),
    ("suite_failing_after_fixes_halts", state(last=did("finish", step="suite", failed="Suite: failed")),
     halted("suite-failed", "review", None, "Suite: failed")),
    ("build_json_needs_suite: none, so no suite step", state(last=did("fix", round=1, found={("conformance", 1, 0): {}})),
     ("finish", None, {"step": "settle", "again": []})),
    ("notes_do_not_halt", state(last=did("finish", step="settle", asked=[])), ("finish", None, {"step": "finish"})),
    ("an asked finding", state(last=did("finish", step="settle", asked=["asked: q"])),
     halted("question", "review", None, "asked: q")),
    ("a plan gap", state(last=did("finish", step="settle", asked=["asked: g"], gap=True)),
     halted("plan-gap", "review", None, "asked: g")),
    ("finished", state(last=did("finish", step="finish"), built=True), ("finish", None, {"step": "report"})),
    ("brief: the first outline in build order, before the prepare review", state(
        OUTLINES, did("prepare", step="check", fresh=True), assumptions=[{"status": "open"}]),
     ("brief", "01.1", {"up": 0, "problems": [], "fresh": True})),
    ("brief: a plan-check that failed goes to the prepare review", state(
        OUTLINES, did("prepare", step="check", fresh=True, plan_check="E1")),
     ("revise", None, {"say": "prepare: plan-check failed"})),
    ("brief: after the prepare review, the outlines first", state(
        OUTLINES, did("revise", what="prepare", word="revised")), ("brief", "01.1", {"up": 0, "fresh": False})),
    ("brief: after an unchanged prepare review, the outlines first", state(
        OUTLINES, did("revise", what="prepare", word="unchanged")), ("brief", "01.1", {"up": 0, "fresh": False})),
    ("brief: a rerun writes the briefs left", state(OUTLINES, did("prepare", step="check", fresh=False)),
     ("brief", "01.1", {"up": 0, "fresh": False})),
    ("brief: the next outline after one is written", state(
        {**OUTLINES, "01.1": FULL}, did("brief", "01.1", up=0, problems=[], fresh=True)),
     ("brief", "01.2", {"up": 0, "problems": []})),
    ("brief: a failed gate again at the next up with its problems", state(
        OUTLINES, did("brief", "01.1", up=0, problems=[PROBLEM], fresh=True)),
     ("brief", "01.1", {"up": 0, "tries": 1, "problems": [PROBLEM]})),
    ("brief: the third try", state(OUTLINES, did("brief", "01.1", up=0, tries=1, problems=[PROBLEM], fresh=True)),
     ("brief", "01.1", {"up": 0, "tries": 2, "problems": [PROBLEM]})),
    ("brief: a retry keeps the earlier tries' problems", state(OUTLINES, did(
        "brief", "01.1", up=0, tries=1, shown=[PROBLEM], problems=[{**PROBLEM, "msg": "no files"}, PROBLEM],
        fresh=True)),
     ("brief", "01.1", {"up": 0, "tries": 2, "problems": [PROBLEM, {**PROBLEM, "msg": "no files"}]})),
    ("brief: the third failure halts", state(OUTLINES, did("brief", "01.1", up=0, tries=2, problems=[PROBLEM],
                                                           fresh=True)),
     halted("brief-failed", "prepare", "01.1", "stage 01.1: the brief failed 3 tries: src/a.py: no goal")),
    ("brief: questions halt", state(OUTLINES, did("brief", "01.1", up=0, problems=[], questions=True, fresh=True)),
     halted("brief-questions", "prepare", "01.1", "stage 01.1: the brief call asked questions, in questions.json")),
    ("brief: none left, the prepare review", state(
        {"01.1": FULL, "01.2": FULL}, did("brief", "01.2", up=0, problems=[], fresh=True),
        assumptions=[{"status": "open"}]), ("revise", None, {"say": "prepare: an open assumption"})),
    ("brief: none left, the builds", state(
        {"01.1": FULL, "01.2": FULL}, did("brief", "01.2", up=0, problems=[], fresh=True)),
     ("build", "01.1", {"say": "prepare: skipped (nothing unresolved)"})),
    ("brief: none left on a rerun, the builds", state(
        {"01.1": FULL, "01.2": FULL}, did("brief", "01.2", up=0, problems=[], fresh=False)), ("build", "01.1", {})),
    ("brief: full briefs need none", state({"01.1": FULL}, did("prepare", step="check", fresh=True)),
     ("build", "01.1", {"say": "prepare: skipped (nothing unresolved)"})),
    ("brief: a halt in the call is reported at prepare", state(last=did("brief", "01.1", halt={
        "reason": "build-error", "detail": "signed out"})), halted("build-error", "prepare", "01.1", "signed out")),
]


@pytest.mark.parametrize("given, expected", [row[1:] for row in STEPS], ids=[row[0] for row in STEPS])
def test_step_table(given, expected):
    kind, sid, args = next_action(given)
    assert (kind, sid, {k: args.get(k) for k in expected[2]}) == expected


VERDICTS = [  # old test, exit, stalls before, background, refused, verdict
    ("stalled_call_is_undone_and_run_again", 7, 0, False, None, "rerun"),
    ("stalled_call_is_undone_and_run_again: the rerun", 0, 1, False, None, "done"),
    ("second_stall_halts", 7, 1, False, None, "stalled"),
    ("background_stall_halts_at_once", 10, 0, True, None, "stalled"),
    ("background_stall_halts_at_once: a background flag", 7, 0, True, None, "stalled"),
    ("refused_call_waits_and_runs_again", 1, 0, False, {"resetsAt": 1}, "wait"),
    ("refused_call_waits_and_runs_again: the rerun", 0, 0, False, None, "done"),
    ("stalled_prepare_runs_again", 7, 0, False, None, "rerun"),
    ("background_stalled_prepare_runs_again", 10, 0, False, None, "stalled"),
    ("a budget stop is done", 8, 0, False, None, "done"),
]


@pytest.mark.parametrize("exit, stalls, background, refused, verdict", [r[1:] for r in VERDICTS],
                         ids=[r[0] for r in VERDICTS])
def test_call_verdicts(exit, stalls, background, refused, verdict):
    assert call_verdict(exit, stalls, background, refused) == verdict


def test_dependency_halt():
    builds_on = {"context": {"builds_on": [{"source": "01.3", "what": "w"}, {"source": "phase 00", "what": "w"}]}}
    later = {"01.1": DONE, "01.2": stage("after 01.1", **builds_on), "01.3": stage("after 01.1")}
    kind, sid, args = next_action(state(later, did("commit", "01.1")))
    assert (kind, sid, args["reason"], args["step"]) == ("halt", "01.2", "dependency", "build")
    assert args["detail"] == "stage 01.2 builds on 01.3, which is not committed"
    # an order cycle leaves its stages last, unordered: the first is not dispatched before the other
    cycle = {"01.1": DONE, "01.2": stage("after 01.3"), "01.3": stage("after 01.2")}
    assert next_action(state(cycle, did("commit", "01.1")))[2]["detail"] == \
        "stage 01.2 builds on 01.3, which is not committed"
    committed = {**later, "01.3": DONE}
    assert next_action(state(committed, did("commit", "01.1")))[:2] == ("build", "01.2")


def test_every_halt_reason_is_in_the_phase_schema():
    import json
    from pathlib import Path
    schema = json.loads((Path(__file__).parents[2] / "skills/plan-in-phases/phase.schema.json").read_text())
    assert set(NEXT) <= set(schema["definitions"]["halt_reason"]["enum"])


def test_brief_retry_resumes_the_failed_try():
    pair = {"model": "m", "effort": "high", "tier": 1}
    failed = did("brief", "01.1", up=1, tries=0, problems=[PROBLEM], fresh=True, folder="/w/03-brief-01.1", pair=pair)
    retry = next_action(state(OUTLINES, failed))
    assert {k: retry.args[k] for k in ("up", "tries", "after", "pair")} == {
        "up": 1, "tries": 1, "after": "/w/03-brief-01.1", "pair": pair}
    # a try that found no folder retries on the same up with no session to resume
    bare = next_action(state(OUTLINES, did("brief", "01.1", up=1, tries=0, problems=[PROBLEM], fresh=True,
                                           folder=None, pair=pair)))
    assert (bare.args["up"], bare.args["tries"]) == (1, 1) and "after" not in bare.args and "pair" not in bare.args
    # the cap counts tries: up 0 on the third failure halts, up 2 on the second does not
    third = next_action(state(OUTLINES, {**failed, "up": 0, "tries": 2}))
    assert third.kind == "halt" and third.args["reason"] == "brief-failed"
    assert next_action(state(OUTLINES, {**failed, "up": 2, "tries": 1})).kind == "brief"
