"""The plan driver's next step for each state, and the planning report from a sample plan folder."""
import json

import pytest

from pd.render.planning import planning_report
from pd.rules.plan_driver import PlanState, next_plan_action

PLAN = {"phases": [{"phase": "01", "dir": "01-a", "kind": "work"}, {"phase": "02", "dir": "02-b", "kind": "work"},
                   {"phase": "03", "dir": "03-d", "kind": "docs"}],
        "outcomes": [{"id": "O1", "phase": "02"}, {"id": "O2"}], "existing": [{"name": "old"}]}
STAGES = {"01": {"01.1": {"phase": "01", "brief": {"provides": [{"name": "api"}, {"name": "old"}]}}},
          "02": {"02.1": {"phase": "02", "brief": {"provides": [{"name": "api"}]}}},
          "03": {"03.1": {"phase": "03", "brief": {}}}}
BUILD = {"type": "gap", "when": "build", "phase": "01", "stage": None, "evidence": "e", "recommendation": "r"}
NOW = {**BUILD, "when": "now"}
MOVED = {**BUILD, "when": "plan", "files": ["docs/x.md"]}  # an outline review finding no phase listed
LISTS = {**PLAN, "phases": [{**PLAN["phases"][0], "files": [{"path": "docs/x.md"}]}, *PLAN["phases"][1:]]}
QUESTION = {"question": "q?", "options": ["a", "b"], "recommendation": "a", "why": "w"}


def ran(*calls, findings=None):
    """planning.json with an accepted run of each (layer, phase) of calls."""
    return {"runs": [{"layer": layer, "phase": phase, "result": "accepted", "findings": findings}
                     for layer, phase in calls]}


OUTLINED = ran(("outline", "01"), ("outline", "02"), ("outline", "03"))
REVIEWED = ran(("architecture", None), ("outline", "01"), ("outline-review", "01"), ("outline", "02"),
               ("outline-review", "02"), ("outline", "03"), ("outline-review", "03"))


def runs(*rows):
    """planning.json with a run of each (layer, phase, result, findings) of rows."""
    return {"runs": [{"layer": layer, "phase": phase, "result": result, "findings": findings}
                     for layer, phase, result, findings in rows]}


def problem(kind, file="plan.json", where="x"):
    return {"file": file, "where": where, "kind": kind, "msg": "m", "level": "error"}


def did(kind, phase=None, result="accepted", tries=None, **outcome):
    """The outcome of the action kind on phase, its run's tries so far."""
    layer = {"revise": "outline" if phase else "plan"}.get(kind, kind)
    return {"kind": kind, "layer": layer, "phase": phase, "up": 0, "result": result,
            "run": {"tries": tries or {}}, **outcome}


def state(last=None, plan=PLAN, phases=None, planning=None, size="full"):
    return PlanState(plan, STAGES if phases is None else phases, planning or {"runs": []}, last, size, {})


def check(problems, tries=None):
    return state({"kind": "finish", "step": "check", "problems": problems, "run": {"tries": tries or {}}},
                 planning=REVIEWED)


PAIR = {"model": "opus", "effort": "high", "tier": 3}
OPEN = {"session": "s1", "folder": "/work/01-plan", "pair": PAIR}  # a failed step that left a session
RESUMED = {"retry": True, "after": "/work/01-plan", "pair": PAIR}
FRESH = {"retry": True, "after": None, "pair": None}
FAILED_DEPENDS = [problem("depends", "01-a/01.1.json", "01.1"), problem("order", "01-a/01.1.json", "01.1")]
STEPS = [
    ("no plan.json", state(plan=None, phases={}), ("plan", "plan", None, 0), {}),
    ("full plan: its review", state(phases={}), ("architecture", "architecture", None, 0), {}),
    ("quick plan: the first outline", state(phases={}, size="quick"), ("outline", "outline", "01", 0),
     {"findings": []}),
    ("build findings go to their phase's outline",
     state(phases={}, planning=runs(("architecture", None, "accepted", [BUILD, {**BUILD, "phase": "02"}, NOW]),
                                    ("plan", None, "accepted", None))),
     ("outline", "outline", "01", 0), {"findings": [BUILD]}),
    ("an outlined phase: its review",
     state(phases={"01": STAGES["01"]}, planning=ran(("architecture", None), ("outline", "01"))),
     ("outline-review", "outline-review", "01", 0), {}),
    ("a reviewed phase: the next outline",
     state(phases={"01": STAGES["01"]},
           planning=ran(("architecture", None), ("outline", "01"), ("outline-review", "01"))),
     ("outline", "outline", "02", 0), {}),
    ("every phase outlined and reviewed", state(planning=REVIEWED), ("finish",), {"step": "check"}),
    ("quick: every phase outlined", state(size="quick", planning=OUTLINED), ("finish",), {"step": "check"}),
    ("a failed plan gate", state(did("plan", result="failed", problems=[problem("id")]), plan=None, phases={}),
     ("plan", "plan", None, 0), {"problems": [problem("id")]}),
    ("a second failed plan gate", state(did("plan", result="failed", tries={"plan": 1}, problems=[problem("id")])),
     ("plan", "plan", None, 0), {}),
    ("a third failed plan gate", state(did("plan", result="failed", tries={"plan": 2}, problems=[problem("id")])),
     ("halt", "plan-failed", "plan", None), {}),
    ("a rejected plan call", state(did("plan", result="rejected", outside=["app/x.py"]), plan=None, phases={}),
     ("plan", "plan", None, 0), {}),
    ("a failed outline gate", state(did("outline", "01", result="failed", problems=FAILED_DEPENDS[1:]),
                                    phases={}, planning=REVIEWED),
     ("outline", "outline", "01", 0), {"problems": FAILED_DEPENDS[1:]}),
    ("a depends problem in an outline gate", state(did("outline", "01", result="failed", problems=FAILED_DEPENDS),
                                                   phases={}, planning=REVIEWED),
     ("revise", "plan", None, 0), {"problems": FAILED_DEPENDS[:1]}),
    ("a third depends problem in an outline gate",
     state(did("outline", "01", result="failed", tries={"plan": 2}, problems=FAILED_DEPENDS), planning=REVIEWED),
     ("halt", "outline-failed", "plan", None), {}),
    ("a third failed outline gate", state(did("outline", "02", result="failed", tries={"outline 02": 2},
                                              problems=[problem("x", "02-b/02.1.json")]), planning=REVIEWED),
     ("halt", "outline-failed", "outline", "02"), {}),
    ("questions", state(did("plan", result="questions", questions=[QUESTION]), plan=None, phases={}),
     ("halt", "questions", "plan", None), {"questions": [QUESTION], "stage": None}),
    ("a halt the call raised", state({**did("outline", "01"), "halt": {"reason": "stalled", "detail": "d"}}),
     ("halt", "stalled", "outline", "01"), {}),
    ("architecture now findings", state(did("architecture", findings=[NOW, BUILD]), phases={},
                                        planning=ran(("architecture", None))),
     ("revise", "plan", None, 0), {"review": True, "findings": [NOW]}),
    ("architecture build findings only", state(did("architecture", findings=[BUILD]), phases={},
                                               planning=ran(("architecture", None), findings=[BUILD])),
     ("outline", "outline", "01", 0), {"findings": [BUILD]}),
    ("a rerun after the plan revise halted",
     state(phases={}, planning=runs(("plan", None, "accepted", None), ("architecture", None, "accepted", [NOW]),
                                    ("plan", None, "questions", None))),
     ("revise", "plan", None, 0), {"review": True, "findings": [NOW]}),
    ("a rerun after plan-failed", state(phases={}, planning=runs(*[("plan", None, "failed", None)] * 3)),
     ("plan", "plan", None, 0), {}),
    ("quick: a rerun after plan-failed",
     state(phases={}, size="quick", planning=runs(*[("plan", None, "failed", None)] * 3)), ("plan", "plan", None, 0),
     {}),
    ("a plan revise passed after the review",
     state(phases={}, planning=runs(("architecture", None, "accepted", [NOW]), ("plan", None, "accepted", None))),
     ("outline", "outline", "01", 0), {}),
    ("a rerun after the outline revise halted",
     state(phases={"01": STAGES["01"]}, planning=runs(("architecture", None, "accepted", None),
                                                      ("outline", "01", "accepted", None),
                                                      ("outline-review", "01", "accepted", [NOW]),
                                                      ("outline", "01", "stalled", None))),
     ("revise", "outline", "01", 0), {"review": True, "findings": [NOW]}),
    ("a rerun after a failed outline gate",
     state(phases={"01": STAGES["01"]}, planning=runs(("architecture", None, "accepted", None),
                                                      ("outline", "01", "failed", None))),
     ("outline", "outline", "01", 0), {}),
    ("an outline retry keeps the review's build findings",
     state(did("outline", "01", result="error"), phases={}, planning=ran(("architecture", None), findings=[BUILD])),
     ("outline", "outline", "01", 0), {"findings": [BUILD]}),
    ("a failed architecture call", state(did("architecture", result="error"), phases={}),
     ("architecture", "architecture", None, 1), {}),
    ("outline review now findings", state(did("outline-review", "01", findings=[NOW, BUILD]),
                                          phases={"01": STAGES["01"]}, planning=ran(("architecture", None))),
     ("revise", "outline", "01", 0), {"review": True, "findings": [NOW], "notes": [BUILD]}),
    ("outline review build findings go to the notes",
     state(did("outline-review", "01", findings=[BUILD]), phases={"01": STAGES["01"]},
           planning=ran(("architecture", None), ("outline", "01"), ("outline-review", "01"))),
     ("outline", "outline", "02", 0), {"notes": [BUILD]}),
    ("an unlisted file goes to a plan revise, not the notes",
     state(did("outline-review", "01", findings=[MOVED, NOW, BUILD]), phases={"01": STAGES["01"]},
           planning=ran(("architecture", None))),
     ("revise", "plan", None, 0), {"review": True, "findings": [MOVED], "notes": [BUILD]}),
    ("a rerun after the unlisted-file plan revise halted",
     state(phases={"01": STAGES["01"]}, planning=runs(("architecture", None, "accepted", None),
                                                      ("outline", "01", "accepted", None),
                                                      ("outline-review", "01", "accepted", [MOVED]))),
     ("revise", "plan", None, 0), {"review": True, "findings": [MOVED]}),
    ("the phase that now lists the file is outlined again with it",
     state(plan=LISTS, phases={"01": STAGES["01"]},
           planning=runs(("architecture", None, "accepted", None), ("outline", "01", "accepted", None),
                         ("outline-review", "01", "accepted", [MOVED]), ("plan", None, "accepted", None))),
     ("outline", "outline", "01", 0), {"findings": [MOVED]}),
    ("the moved finding joins its phase's outline revise",
     state(plan=LISTS, phases={"01": STAGES["01"]},
           planning=runs(("architecture", None, "accepted", None), ("outline", "01", "accepted", None),
                         ("outline-review", "01", "accepted", [MOVED, NOW]), ("plan", None, "accepted", None))),
     ("revise", "outline", "01", 0), {"review": True, "findings": [NOW, MOVED]}),
    ("outlined again: the next phase",
     state(plan=LISTS, phases={"01": STAGES["01"]},
           planning=runs(("architecture", None, "accepted", None), ("outline", "01", "accepted", None),
                         ("outline-review", "01", "accepted", [MOVED]), ("plan", None, "accepted", None),
                         ("outline", "01", "accepted", None))),
     ("outline", "outline", "02", 0), {"findings": []}),
    ("the plan revise after the review fails: again with its problems",
     state(did("revise", result="failed", review=True, findings=[NOW], problems=[problem("id")]), planning=REVIEWED),
     ("revise", "plan", None, 0), {"review": True, "findings": [NOW], "problems": [problem("id")]}),
    ("the plan revise fails its last try", state(did("revise", result="failed", review=True, findings=[NOW],
                                                     problems=[problem("id")], tries={"plan": 2}), planning=REVIEWED),
     ("halt", "plan-failed", "plan", None), {}),
    ("the outline revise after the review fails: again with its problems",
     state(did("revise", "01", result="failed", review=True, findings=[NOW],
               problems=[problem("x", "01-a/01.1.json")])),
     ("revise", "outline", "01", 0), {"review": True, "findings": [NOW], "problems": [problem("x", "01-a/01.1.json")]}),
    ("an outline revise with no output halts", state(did("revise", "01", result="error", review=True, findings=[NOW])),
     ("halt", "outline-failed", "outline", "01"), {}),
    ("a revise passed: no second review", state(did("revise", review=True), planning=REVIEWED), ("finish",),
     {"step": "check"}),
    ("the full check passed", check([]), ("finish",), {"step": "report"}),
    ("coverage: the outcome's phase", check([problem("coverage", where="O1")]), ("outline", "outline", "02", 0), {}),
    ("coverage of an outcome with no phase", check([problem("coverage", where="O2")]), ("revise", "plan", None, 0),
     {}),
    ("registry: the later provider", check([problem("registry", where="api")]), ("outline", "outline", "02", 0),
     {}),
    ("registry: the stage provider over existing", check([problem("registry", where="old")]),
     ("outline", "outline", "01", 0), {}),
    ("existing and provided: plan.json's", check([problem("existing", where="old")]), ("revise", "plan", None, 0), {}),
    ("depends: level 1", check([problem("depends", "02-b/02.1.json", "02.1")]), ("revise", "plan", None, 0), {}),
    ("a phase file's problem", check([problem("order", "02-b/02.1.json", "02.1")]), ("outline", "outline", "02", 0),
     {}),
    ("plan.json's problems before a phase's", check([problem("order", "02-b/02.1.json"), problem("id")]),
     ("revise", "plan", None, 0), {"problems": [problem("id")]}),
    ("full check tries count in the layer's three", check([problem("coverage", where="O1")], {"outline 02": 2}),
     ("halt", "outline-failed", "outline", "02"), {}),
    ("a plan retry resumes at the failed step's up",
     state(did("plan", result="failed", up=1, tries={"plan": 1}, problems=[problem("id")], **OPEN)),
     ("plan", "plan", None, 1), RESUMED),
    ("an outline retry after a rejected try resumes at its up",
     state(did("outline", "01", result="rejected", up=1, tries={"outline 01": 1}, outside=["app/x.py"], **OPEN),
           phases={}, planning=REVIEWED),
     ("outline", "outline", "01", 1), {**RESUMED, "findings": []}),
    ("an outline retry whose try left no session starts a new one",
     state(did("outline", "01", result="error", up=1, tries={"outline 01": 1}, folder="/work/x", pair=PAIR),
           phases={}, planning=REVIEWED),
     ("outline", "outline", "01", 1), FRESH),
    ("a plan revise retry after the review resumes at its up",
     state(did("revise", result="failed", review=True, findings=[NOW], problems=[problem("id")], up=1,
               tries={"plan": 1}, **OPEN), planning=REVIEWED),
     ("revise", "plan", None, 1), {**RESUMED, "review": True}),
    ("an outline revise retry after the review resumes at its up",
     state(did("revise", "01", result="failed", review=True, findings=[NOW], up=1, tries={"outline 01": 1},
               problems=[problem("x", "01-a/01.1.json")], **OPEN)),
     ("revise", "outline", "01", 1), {**RESUMED, "review": True}),
    ("a revise retry sent from a depends problem resumes when it fails again",
     state(did("revise", result="failed", up=1, tries={"plan": 1}, problems=[problem("id")], **OPEN),
           planning=REVIEWED),
     ("revise", "plan", None, 1), RESUMED),
    ("a failed architecture call retries fresh at the next up",
     state(did("architecture", result="error", tries={"architecture": 1}, **OPEN), phases={}),
     ("architecture", "architecture", None, 2), {"after": None, "retry": None}),
    ("a failed outline review retries fresh at the next up",
     state(did("outline-review", "01", result="error", tries={"outline-review 01": 1}, **OPEN),
           phases={"01": STAGES["01"]}),
     ("outline-review", "outline-review", "01", 2), {"after": None, "retry": None}),
    ("a final-check retry starts a new session at up 0",
     check([problem("coverage", where="O1")], {"plan": 1}), ("outline", "outline", "02", 0),
     {**FRESH, "up": 0}),
    ("a depends retry starts a new session at the failed outline's up",
     state(did("outline", "01", result="failed", up=1, tries={"outline 01": 1}, problems=FAILED_DEPENDS, **OPEN),
           planning=REVIEWED),
     ("revise", "plan", None, 1), FRESH),
    ("a third failed try with a session still halts",
     state(did("plan", result="failed", up=1, tries={"plan": 2}, problems=[problem("id")], **OPEN)),
     ("halt", "plan-failed", "plan", None), {}),
]


def _shape(a):
    if a.kind == "halt":
        return "halt", a.args["reason"], a.args["layer"], a.args["phase"]
    if a.kind == "finish":
        return ("finish",)
    return a.kind, a.args["layer"], a.args["phase"], a.args["up"]


@pytest.mark.parametrize("given,shape,args", [x[1:] for x in STEPS], ids=[x[0] for x in STEPS])
def test_plan_steps(given, shape, args):
    action = next_plan_action(given)
    assert _shape(action) == shape
    assert {k: action.args.get(k) for k in args} == args
    assert action.kind != "halt" or action.args["next"]


RUN = {"layer": "outline", "phase": "01", "stage": None, "role": "outline", "model": "opus", "effort": "high",
       "tier": 3, "tokens": 1200, "cache_read": 800, "cost": 0.5, "seconds": 42, "started": "t", "result": "accepted",
       "gate": [], "findings": None, "outside": []}


def test_planning_report(tmp_path):
    planning = {"runs": [{**RUN, "layer": "plan", "role": "plan", "phase": None, "result": "rejected", "outside": ["app/x.py"],
                          "tokens": None, "cost": None},
                         RUN, {**RUN, "layer": "outline-review", "role": "pass", "findings": [NOW]},
                         {**RUN, "result": "stalled", "cost": "unknown"},
                         {**RUN, "step": "draft", "result": "drafted"}, {**RUN, "step": "items"}],
                "halt": {"reason": "questions", "detail": "asked 1"}, "halts": [],
                "planned_tiers": {"1": {"stages": 2, "cost": 1.5}, "3": {"stages": 1, "cost": 4}}}
    def item(kind, verdict, **fields):
        answer = {"verdict": verdict, "reason": "", "command": "", "file": "", "model": "sonnet", "effort": "high"}
        return {"id": "x1", "kind": kind, "evidence": "e", "rule": "r", "file": "", **fields, "answer": answer}
    unanswered = {k: v for k, v in item("check", "in_checks").items() if k != "answer"}
    items = [item("kept", "kept"), item("candidate", "keep"), item("kept", "kept"), unanswered]
    (tmp_path / "01-a").mkdir()
    (tmp_path / "plan.json").write_text(json.dumps(PLAN))
    (tmp_path / "planning.json").write_text(json.dumps(planning))
    (tmp_path / "01-a" / "phase.json").write_text("{}")
    (tmp_path / "01-a" / "01.1.json").write_text(json.dumps({"brief": {}, "record": {"items": items[:2]}}))
    (tmp_path / "01-a" / "01.2.json").write_text(json.dumps({"brief": {"kept": [{"fact": "f", "reason": "r"}]},
                                                             "record": {"items": items[2:]}}))
    assert planning_report(str(tmp_path)) == [
        "Planning calls:",
        "  - plan: plan opus high, tier 3, ? tokens, 800 cache read, ?, 42s, rejected",
        "  - outline 01: outline opus high, tier 3, 1200 tokens, 800 cache read, $0.50, 42s, accepted",
        "  - outline-review 01: pass opus high, tier 3, 1200 tokens, 800 cache read, $0.50, 42s, accepted, 1 findings",
        "  - outline 01: outline opus high, tier 3, 1200 tokens, 800 cache read, ?, 42s, stalled",
        "  - outline 01 draft: outline opus high, tier 3, 1200 tokens, 800 cache read, $0.50, 42s, drafted",
        "  - outline 01 items: outline opus high, tier 3, 1200 tokens, 800 cache read, $0.50, 42s, accepted",
        "Boundary rejections: 1",
        "  - plan: app/x.py",
        "Item verdicts: candidate keep sonnet high 1, kept kept sonnet high 2",
        "Tiers as planned: 1: 2, 3: 1; estimated build cost: 5.5",
        "Halt: questions: asked 1"]
    assert planning_report(str(tmp_path / "01-a")) == ["Planning calls:", "Boundary rejections: 0",
                                                       "Item verdicts: none", "Tiers as planned: none", "Halt: none"]


def test_unlisted_findings_marked_and_gated():
    from pd.rules.plan_driver import mark_unlisted, unlisted_problems
    found = {**BUILD, "files": ["docs/x.md", "app/a.py"]}
    plan = {"phases": [{"phase": "01", "files": [{"path": "app/a.py"}]}]}
    assert mark_unlisted(plan, [found, {**BUILD, "files": ["app/a.py"]}, BUILD]) == [
        {**found, "when": "plan"}, {**BUILD, "files": ["app/a.py"]}, BUILD]
    assert [p["where"] for p in unlisted_problems(plan, [{**found, "when": "plan"}])] == ["docs/x.md"]
    assert unlisted_problems(LISTS, [MOVED]) == []
