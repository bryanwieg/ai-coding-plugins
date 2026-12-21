"""layer_session: which earlier run of a layer a re-entry may resume; session_tries: the tries of a revise whose reads
its session still holds."""
import calendar
import time

import pytest

from pd.rules.plan_entries import layer_session, session_tries

NOW = calendar.timegm(time.strptime("2026-12-20T12:00:00Z", "%Y-%m-%dT%H:%M:%SZ"))


def run(ended_ago, **more):
    stamp = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(NOW - ended_ago))
    return {"layer": "outline", "phase": "01", "session": "s", "folder": "f", "ended": stamp, "result": "accepted",
            **more}


@pytest.mark.parametrize("runs, found", [
    ([run(2999, folder="a")], "a"),
    ([run(3000, folder="a")], None),
    ([run(100, folder="a", result="stalled")], None),
    ([run(100, folder="a", phase="02")], None),
    ([run(100, folder="a", session=None)], None),
    ([run(100, folder="a"), run(200, folder="b")], "b"),  # the last run, not the freshest
    ([run(100, folder="a"), run(3500, folder="b")], None),  # no look back past the last run
])
def test_layer_session_is_the_last_run_of_the_layer_ended_under_3000_seconds_ago(runs, found):
    got = layer_session({"runs": runs}, "outline", "01", NOW)
    assert (got and got["folder"]) == found


def tried(folder, session, layer="outline", result="failed", **more):
    return {"layer": layer, "phase": "01", "session": session, "folder": folder, "result": result, **more}


# the runs of a revise that halted outline-failed: the layer's draft, its review, three tries of one resumed session
# that each read other files, then the step-up try's new session
HALTED = [tried("draft", "author", result="accepted"), tried("review", "reviewer", "outline-review", "accepted"),
          tried("try-1", "author"), tried("try-2", "author"), tried("try-3", "author"), tried("step-up", "stepped")]


@pytest.mark.parametrize("upto, folders", [
    (3, ["try-1"]),
    (5, ["try-1", "try-2", "try-3"]),  # a resumed retry holds what the tries before it read
    (6, ["step-up"]),  # a new session holds none of it
    (2, []),
])
def test_session_tries_are_the_revise_tries_of_the_last_runs_session_since_the_review(upto, folders):
    assert session_tries(HALTED[:upto], "outline", "01") == folders


def test_session_tries_leave_out_a_check_and_another_phase():
    runs = [*HALTED[:3], tried("check", "reviewer", "outline-review", "accepted", step="check"),
            {**tried("other", "author"), "phase": "02"}, tried("try-2", "author")]
    assert session_tries(runs, "outline", "01") == ["try-1", "try-2"]
