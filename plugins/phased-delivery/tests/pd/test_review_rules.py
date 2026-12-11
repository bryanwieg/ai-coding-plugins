import pytest

from pd.rules.review import (FixStep, after_fix, after_unfixed, first_state, fix_halt, fix_plan, fix_tests,
                             round_entries, still_measured, suite_reused)


def finding(type_="unneeded-code", sid="01.1", action="fix", file="src/one.txt", line=1, **more):
    return {"type": type_, "severity": "should-fix", "stage": sid, "file": file, "line": line, "evidence": "e",
            "action": action, "fix_paths": [], "removes": [], **more}


def stage(*paths):
    return {"brief": {"files": [{"path": p} for p in paths]}, "record": {}}


STAGES = {"01.1": stage("src/one.txt"), "01.2": stage("src/two.txt")}
LIMIT = finding("structure", kind="limit", level="high", severity="blocking")
DUP = finding("reuse", kind="duplicate", level="low")
DRIVER = finding("structure", kind="limit", level="medium", by="driver")
HIGH = {"level": "high", "kind": "limit", "file": "src/big.py", "line": 1, "name": "big", "metric": "statements",
        "value": 42, "limit": 25, "detail": "new", "edited": False}
HIGH_LINE = "  - high limit src/big.py:1 big statements 42/25: new; base: new code"


def routed(*found, planned=(), stages=None):
    return fix_plan({("conformance", 1, i): f for i, f in enumerate(found)}, stages or STAGES, None, set(planned),
                    "docs/plan")


THREE = {**STAGES, "01.3": stage("src/three.txt")}
C0, C1, C2 = (("conformance", 1, i) for i in range(3))


def fixing(found=(LIMIT,), tries=0, routed=True, moved=False, sid="01.1", outside=()):
    return {"stage": sid, "found": list(found), "tries": tries, "routed": routed, "moved": moved,
            "outside": list(outside)}


ROWS = [  # old test, the decision, what it decides
    ("one_fix_call_per_stage",
     lambda: fix_plan({("conformance", 1, 0): finding(), ("conformance", 1, 1): finding(line=2)}, STAGES, None,
                      set(), "docs/plan"),
     [FixStep("01.1", [("conformance", 1, 0), ("conformance", 1, 1)], "fix")]),
    ("one_fix_call_per_stage: stages in the order of their first finding",
     lambda: fix_plan({("conformance", 1, 0): finding(sid="01.2"), ("conformance", 1, 1): finding(),
                       ("conformance", 1, 2): finding(sid="01.2", line=3)}, STAGES, None, set(), "docs/plan"),
     [FixStep("01.2", [("conformance", 1, 0), ("conformance", 1, 2)], "fix"),
      FixStep("01.1", [("conformance", 1, 1)], "fix")]),
    ("fix_tests: test paths of file and fix_paths, in order, once each",
     lambda: fix_tests([finding("bug", fix_paths=["src/one.txt", "tests/test_b.py"]),
                        finding("test", file="tests/test_a.py", fix_paths=["tests/test_b.py", "tests/test_a.py"])]),
     ["tests/test_b.py", "tests/test_a.py"]),
    ("fix_tests: findings naming no test path", lambda: fix_tests([finding(), finding("bug")]), []),
    ("fix_outside_moves_to_owning_stage",
     lambda: after_fix(fixing([finding("bug")], outside=["src/two.txt"]), "w", [], STAGES),
     ("move", fixing([finding("bug", sid="01.2")], moved=True, sid="01.2", outside=["src/two.txt"]))),
    ("fix_outside_moves_to_owning_stage: the why text alone moves nothing",
     lambda: after_fix(fixing([finding("bug")]), "outside src/two.txt", [], STAGES), ("up", None)),
    ("fix_outside_moves_to_owning_stage: moved once only",
     lambda: after_fix(fixing([finding("bug", sid="01.2")], moved=True, sid="01.2", outside=["src/one.txt"]), "w", [],
                       STAGES),
     ("revise", ["  - the fix of 01.2 needs src/one.txt, outside its files and not all in one other stage"])),
    ("fix_outside_moves_to_owning_stage: no owner in round 2",
     lambda: after_fix(fixing([finding()], routed=False, outside=["src/one.txt", "src/two.txt"]), "w", [], STAGES),
     ("halt", ("  - the fix of 01.1 needs src/one.txt, src/two.txt, outside its files and not all in one other "
               "stage\nopen: fix `unneeded-code` in 01.1 at src/one.txt:1: e"))),
    ("three_review_passes: mismeasured", lambda: first_state(("structure", 2, 0), finding(action="mismeasured")),
     "mismeasured"),
    ("three_review_passes: the record of both rounds",
     lambda: round_entries({("structure", 2, 0): finding(action="mismeasured")},
                           [{"index": 0, "status": "mismeasured", "pass": "structure", "round": 1}])[1],
     [{"index": 0, "status": "mismeasured", "pass": "structure", "round": 1},
      {"index": 0, "status": "mismeasured", "pass": "structure", "round": 2}]),
    ("review_rounds_bounded: round 2 local fix", lambda: first_state(("reuse", 2, 0), finding(size="local")), "open"),
    ("review_rounds_bounded: round 2 wide fix", lambda: first_state(("reuse", 2, 0), finding(size="stage")), "noted"),
    ("review_rounds_bounded: conformance round 2", lambda: first_state(("conformance", 2, 0), finding()), "open"),
    ("review_rounds_bounded: a note", lambda: first_state(("conformance", 1, 0), finding(action="note")), "noted"),
    ("review_rounds_bounded: a finding with no stage is not fixed",
     lambda: fix_plan({("reuse", 1, 0): finding(size="local"), ("reuse", 1, 1): finding(sid="phase")}, STAGES, None,
                      set(), "docs/plan"),
     [FixStep("01.1", [("reuse", 1, 0)], "fix")]),
    ("review_rounds_bounded: asked before, answered now; old statuses kept",
     lambda: round_entries({("reuse", 1, 0): finding(), ("reuse", 1, 1): finding()},
                           [{"index": 0, "status": "asked", "pass": "reuse", "round": 1},
                            {"index": 0, "status": "fixed"}]),
     ({("reuse", 1, 0): "answered", ("reuse", 1, 1): "open"},
      [{"index": 0, "status": "fixed"}, {"index": 0, "status": "answered", "pass": "reuse", "round": 1},
       {"index": 1, "status": "open", "pass": "reuse", "round": 1}])),
    ("driver_rules_measured: a driver finding counts as local in round 2",
     lambda: first_state(("structure", 2, 0), DRIVER), "open"),
    ("measured_failure_routing: a size kind goes to the reviser",
     lambda: after_fix(fixing([finding("bug")], tries=1), "measured", [HIGH], STAGES), ("revise", [HIGH_LINE])),
    ("measured_failure_routing: another kind climbs the ladder",
     lambda: after_fix(fixing([DUP], tries=1), "stopped", [], STAGES),
     ("climb", ["  - low duplicate src/one.txt:1: e"])),
    ("measured_failure_routing: climbing, the ladder decides the end",
     lambda: after_fix(fixing([DUP], tries=2), "stopped", [HIGH], STAGES),
     ("climb", [HIGH_LINE, "  - low duplicate src/one.txt:1: e"])),
    ("failed_practice_fix_routing: committed", lambda: after_fix(fixing(), "", [], STAGES), ("fixed", None)),
    ("failed_practice_fix_routing: first failure, one step up",
     lambda: after_fix(fixing(), "cannot", [], STAGES), ("up", None)),
    ("failed_practice_fix_routing: second failure to the reviser",
     lambda: after_fix(fixing(tries=1), "cannot", [], STAGES), ("revise", ["  - high limit src/one.txt:1: e"])),
    ("failed_practice_fix_routing: no kind halts",
     lambda: after_fix(fixing([finding()], tries=1), "cannot", [], STAGES),
     ("halt", "01.1: cannot\nopen: fix `unneeded-code` in 01.1 at src/one.txt:1: e")),
    ("failed_practice_fix_routing: round 2 halts",
     lambda: after_fix(fixing(routed=False, tries=1), "cannot", [], STAGES)[0], "halt"),
    ("failed_practice_fix_routing: the one restart shelves its passes",
     lambda: after_unfixed({}, [("structure", 1, 0), ("structure", 1, 1)]), ("revise", ["structure"])),
    ("failed_practice_fix_routing: restarted once already, noted",
     lambda: after_unfixed({"review_restarts": 1}, [("structure", 1, 0)]), ("noted", [])),
    ("failed_practice_fix_routing: a round 2 failed fix is noted", lambda: fix_halt(2, "fix-failed"), "noted"),
    ("failed_practice_fix_routing: a round 1 failed fix halts", lambda: fix_halt(1, "fix-failed"), "halt"),
    ("failed_practice_fix_routing: another halt in round 2 halts", lambda: fix_halt(2, "build-error"), "halt"),
    ("stale_measured_finding_is_not_fixed: still measured",
     lambda: still_measured({("structure", 1, 0): DRIVER, ("structure", 1, 1): {**DRIVER, "file": "src/b.py"},
                             ("reuse", 1, 0): {**DRIVER, "by": "reviewer"}}, {("src/one.txt", "limit")}),
     {("structure", 1, 0)}),
    ("stale_measured_finding_is_not_fixed: fixed with no call, the others fixed per stage",
     lambda: fix_plan({("structure", 1, 0): DRIVER, ("structure", 1, 1): {**DRIVER, "line": 5},
                       ("conformance", 1, 0): finding(sid="01.2", file="src/two.txt")}, STAGES, {("structure", 1, 1)},
                      set(), "docs/plan"),
     [FixStep("01.1", [("structure", 1, 0)], "fixed"), FixStep("01.1", [("structure", 1, 1)], "fix"),
      FixStep("01.2", [("conformance", 1, 0)], "fix")]),
    ("fix_plan routing: a removed planned name, its last dotted part, is a first plan-gap before fix_paths",
     lambda: routed(finding(line=2), finding(action="remove", removes=["Plan.stage_path"], fix_paths=["src/two.txt"]),
                    planned={"stage_path"}),
     [FixStep("01.1", [C1], "plan-gap"), FixStep("01.1", [C0], "fix")]),
    ("fix_plan routing: a planned name with its class matches the bare removed name",
     lambda: routed(finding(), finding(sid="01.2", file="src/two.txt", removes=["stage_path"]),
                    planned={"Plan.stage_path"}),
     [FixStep("01.2", [C1], "plan-gap"), FixStep("01.1", [C0], "fix")]),
    ("fix_plan routing: an unplanned removed name is not a plan-gap",
     lambda: routed(finding(action="remove", removes=["stage"]), planned={"Plan.stage_path"}),
     [FixStep("01.1", [C0], "fix")]),
    ("fix_plan routing: own files, the plan folder, caches and empty fix_paths stay fix",
     lambda: routed(finding(fix_paths=["src/one.txt", "docs/plan/01/stage.json", "src/__pycache__/one.pyc"]),
                    finding(line=2)),
     [FixStep("01.1", [C0, C1], "fix")]),
    ("fix_plan routing: a bug finding naming a test path owns it",
     lambda: routed(finding("bug", fix_paths=["src/one.txt", "tests/test_one.py"])),
     [FixStep("01.1", [C0], "fix")]),
    ("fix_plan routing: a finding of any type naming a test path owns it",
     lambda: routed(finding(fix_paths=["tests/test_one.py"])),
     [FixStep("01.1", [C0], "fix")]),
    ("fix_plan routing: paths of one other stage move the fix there",
     lambda: routed(finding(fix_paths=["src/two.txt", "docs/plan/01/stage.json"])),
     [FixStep("01.2", [C0], "move")]),
    ("fix_plan routing: paths split between its own stage and another join revise",
     lambda: routed(finding(fix_paths=["src/one.txt", "src/two.txt"])),
     [FixStep("01.1", [C0], "revise")]),
    ("fix_plan routing: paths no stage owns, or two stages own, join the conflicts' revise step",
     lambda: fix_plan({C0: finding(line=9, fix_paths=["src/four.txt"]), ("structure", 1, 0): LIMIT,
                       ("reuse", 1, 0): {**DUP, "action": "remove"},
                       C1: finding(sid="01.2", file="src/two.txt", fix_paths=["src/one.txt", "src/three.txt"])},
                      THREE, None, set(), "docs/plan"),
     [FixStep("01.1", [C0, ("structure", 1, 0), ("reuse", 1, 0), C1], "revise")]),
    ("fix_plan routing: a move to a stage with no finding of its own is ordered by the reported stage",
     lambda: routed(finding(fix_paths=["src/two.txt"]), finding(sid="01.3", file="src/three.txt"), finding(line=2),
                    stages=THREE),
     [FixStep("01.1", [C2], "fix"), FixStep("01.2", [C0], "move"), FixStep("01.3", [C1], "fix")]),
    ("phase_suite_before_review: no run yet, the suite runs", lambda: suite_reused([], "h1"), None),
    ("review_reuses_passing_suite: passed on HEAD",
     lambda: suite_reused([{"exit": 0, "head": "h1", "when": "review"}], "h1"), {"exit": 0, "head": "h1",
                                                                                 "when": "review"}),
    ("review_reuses_passing_suite: failed, runs again", lambda: suite_reused([{"exit": 1, "head": "h1"}], "h1"), None),
    ("review_reuses_passing_suite: another commit", lambda: suite_reused([{"exit": 0, "head": "h0"}], "h1"), None),
]


@pytest.mark.parametrize("decide,expected", [r[1:] for r in ROWS], ids=[r[0] for r in ROWS])
def test_review_table(decide, expected):
    assert decide() == expected


def test_conflicts_to_reviser():
    # a structure fix and a reuse remove on line 1 of one file, and a conformance fix elsewhere in that file
    found = {("conformance", 1, 0): finding(line=9), ("structure", 1, 0): LIMIT,
             ("reuse", 1, 0): {**DUP, "action": "remove"}, ("reuse", 1, 1): finding(sid="01.2", file="src/two.txt")}
    assert fix_plan(found, STAGES, None, set(), "docs/plan") == [
        FixStep("01.1", [("conformance", 1, 0)], "fix"), FixStep("01.2", [("reuse", 1, 1)], "fix"),
        FixStep("01.1", [("structure", 1, 0), ("reuse", 1, 0)], "revise")]
    # one pass's findings on one line do not conflict
    same = {("reuse", 1, 0): DUP, ("reuse", 1, 1): DUP}
    assert fix_plan(same, STAGES, None, set(), "docs/plan") == [
        FixStep("01.1", [("reuse", 1, 0), ("reuse", 1, 1)], "fix")]


def test_stopped_fix_rows():
    stopped_line = "  - the fixer of 01.1 stopped: cannot"
    practiced = ["  - high limit src/one.txt:1: e", "open: fix `unneeded-code` in 01.1 at src/one.txt:2: e"]
    found = [LIMIT, finding(line=2)]
    # a stop ends the fix on any try, with no step up: to the reviser in round 1, a fix-failed halt in round 2
    for tries in (0, 1, 2):
        stop = {**fixing(found, tries=tries), "stopped": True}
        assert after_fix(stop, "cannot", [], STAGES) == ("revise", [stopped_line, *practiced])
    stop = {**fixing(found, routed=False), "stopped": True}
    assert after_fix(stop, "cannot", [], STAGES) == ("halt", "\n".join([stopped_line, *practiced]))
    # an outside stop in round 2 and a failed try's halt list practice findings as practiced_line does
    moved = fixing(found, routed=False, moved=True, outside=["src/two.txt"])
    assert after_fix({**moved, "stopped": True}, "w", [], STAGES) == (
        "halt", "\n".join(["  - the fix of 01.1 needs src/two.txt, outside its files and not all in one other stage",
                           *practiced]))
    assert after_fix(fixing(found, tries=1, routed=False), "cannot", [], STAGES) == (
        "halt", "\n".join(["01.1: cannot", *practiced]))
