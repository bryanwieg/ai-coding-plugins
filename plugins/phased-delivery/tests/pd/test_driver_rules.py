import pytest

from pd.rules.driver import State, call_verdict, next_action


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
LISTED = "  - high limit src/a.py:3 f statements 30/25: was 20; base: was 20"


def state(stages=TWO, last=None, suite="", assumptions=(), notes=(), **record):
    phase = {"brief": {"assumptions": list(assumptions), "notes": list(notes)}, "record": record}
    return State(phase, stages, last, {"suite": suite}, "2026-12-04T00:00:00Z")


def did(kind, sid=None, run=None, **outcome):
    """last: an action of kind on sid carried out, with what it found."""
    return {"kind": kind, "stage": sid, "run": run or {}, **outcome}


STEPS = [  # old test, state, (kind, stage, the args expected among the action's)
    ("resume_after_halt: an attempted phase resumes its build", state(last=did("prepare", step="start")),
     ("build", "01.2", {"fix": False, "up": 0, "down": 0, "shelve": True})),
    ("prepare_only_when_unresolved: an open assumption",
     state({"01.1": stage()}, did("prepare", step="check", fresh=True), assumptions=[{"status": "open"}]),
     ("revise", None, {})),
    ("measured twice on a size kind: practice", state({"01.1": DONE, "01.2": stage(
        attempts=[att("failed", measured=[HIGH])] * 2)}, did("commit", "01.1")),
     ("revise", "01.2", {"practice": True, "premium": False, "listed": LISTED})),
    ("practice on the second revision takes the premium pair", state({"01.1": DONE, "01.2": stage(
        attempts=[att("failed", measured=[HIGH])] * 2)}, did("commit", "01.1", {"practiced": {"01.2": 1}})),
     ("revise", "01.2", {"practice": True, "premium": True})),
]


@pytest.mark.parametrize("given, expected", [row[1:] for row in STEPS], ids=[row[0] for row in STEPS])
def test_step_table(given, expected):
    kind, sid, args = next_action(given)
    assert (kind, sid, {k: args.get(k) for k in expected[2]}) == expected


VERDICTS = [  # old test, exit, stalls before, background, refused, verdict
    ("stalled_call_is_undone_and_run_again", 7, 0, False, None, "rerun"),
    ("second_stall_halts", 7, 1, False, None, "stalled"),
    ("background_stall_halts_at_once", 10, 0, True, None, "stalled"),
    ("background_stall_halts_at_once: a background flag", 7, 0, True, None, "stalled"),
    ("refused_call_waits_and_runs_again", 1, 0, False, {"resetsAt": 1}, "wait"),
]


@pytest.mark.parametrize("exit, stalls, background, refused, verdict", [r[1:] for r in VERDICTS],
                         ids=[r[0] for r in VERDICTS])
def test_call_verdicts(exit, stalls, background, refused, verdict):
    assert call_verdict(exit, stalls, background, refused) == verdict
