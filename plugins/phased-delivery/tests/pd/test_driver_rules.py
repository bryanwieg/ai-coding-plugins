import pytest

from pd.rules.driver import call_verdict


VERDICTS = [
    ("stalled_call_is_undone_and_run_again", 7, 0, False, None, "rerun"),
    ("second_stall_halts", 7, 1, False, None, "stalled"),
    ("background_stall_halts_at_once", 10, 0, True, None, "stalled"),
    ("background_stall_halts_at_once: a background flag", 7, 0, True, None, "stalled"),
    ("refused_call_waits_and_runs_again", 1, 0, False, {"resetsAt": 1}, "moved"),
]


@pytest.mark.parametrize("exit, stalls, background, refused, verdict", [r[1:] for r in VERDICTS],
                         ids=[r[0] for r in VERDICTS])
def test_call_verdicts(exit, stalls, background, refused, verdict):
    assert call_verdict(exit, stalls, background, refused) == verdict
