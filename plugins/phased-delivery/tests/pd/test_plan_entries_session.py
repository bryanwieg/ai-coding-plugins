"""layer_session: which earlier run of a layer a re-entry may resume."""
import calendar
import time

import pytest

from pd.rules.plan_entries import layer_session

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
