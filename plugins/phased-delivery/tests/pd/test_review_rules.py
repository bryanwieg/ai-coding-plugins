import pytest

from pd.rules.review import (FixStep, after_fix, after_unfixed, first_state, fix_plan, suite_reused)


def finding(type_="unneeded-code", sid="01.1", action="fix", file="src/one.txt", line=1, **more):
    return {"type": type_, "severity": "should-fix", "stage": sid, "file": file, "line": line, "evidence": "e",
            "action": action, "fix_paths": [], "removes": [], **more}


def stage(*paths):
    return {"brief": {"files": [{"path": p} for p in paths]}, "record": {}}


STAGES = {"01.1": stage("src/one.txt"), "01.2": stage("src/two.txt")}
LIMIT = finding("structure", kind="limit", level="high", severity="blocking")
DUP = finding("reuse", kind="duplicate", level="low")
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
    ("fix_outside_moves_to_owning_stage: moved once only",
     lambda: after_fix(fixing([finding("bug", sid="01.2")], moved=True, sid="01.2", outside=["src/one.txt"]), "w", [],
                       STAGES),
     ("revise", ["  - the fix of 01.2 needs src/one.txt, outside its files and not all in one other stage"])),
    ("review_rounds_bounded: round 2 wide fix", lambda: first_state(("reuse", 2, 0), finding(size="stage")), "noted"),
    ("review_rounds_bounded: a finding with no stage is not fixed",
     lambda: fix_plan({("reuse", 1, 0): finding(size="local"), ("reuse", 1, 1): finding(sid="phase")}, STAGES, None,
                      set(), "docs/plan"),
     [FixStep("01.1", [("reuse", 1, 0)], "fix")]),
    ("measured_failure_routing: a size kind goes to the reviser",
     lambda: after_fix(fixing([finding("bug")], tries=1), "measured", [HIGH], STAGES), ("revise", [HIGH_LINE])),
    ("failed_practice_fix_routing: second failure to the reviser",
     lambda: after_fix(fixing(tries=1), "cannot", [], STAGES), ("revise", ["  - high limit src/one.txt:1: e"])),
    ("failed_practice_fix_routing: the one restart shelves its passes",
     lambda: after_unfixed({}, [("structure", 1, 0), ("structure", 1, 1)]), ("revise", ["structure"])),
    ("fix_plan routing: paths no stage owns, or two stages own, join the conflicts' revise step",
     lambda: fix_plan({C0: finding(line=9, fix_paths=["src/four.txt"]), ("structure", 1, 0): LIMIT,
                       ("reuse", 1, 0): {**DUP, "action": "remove"},
                       C1: finding(sid="01.2", file="src/two.txt", fix_paths=["src/one.txt", "src/three.txt"])},
                      THREE, None, set(), "docs/plan"),
     [FixStep("01.1", [C0, ("structure", 1, 0), ("reuse", 1, 0), C1], "revise")]),
    ("review_reuses_passing_suite: another commit", lambda: suite_reused([{"exit": 0, "head": "h0"}], "h1"), None),
]


@pytest.mark.parametrize("decide,expected", [r[1:] for r in ROWS], ids=[r[0] for r in ROWS])
def test_review_table(decide, expected):
    assert decide() == expected
