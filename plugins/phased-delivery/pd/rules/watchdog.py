"""The watchdog of a model call as a pure rule: whether a call that has made no progress for a while is stalled.

A call is in one of three states, first match wins: a background task is listed ("background"), a foreground
command runs ("command"), or the model works ("model"). Each state allows limits[state] seconds without
progress; a logged command without output for limits["hung"] seconds is stopped alone, and the third such
stop ends the call ("hung").
"""


def verdict(state: dict, now: float, limits: dict) -> str | None:
    """None while the call works, else the stop reason: the watchdog state that stalled at NOW seconds into the call.

    state holds the open tasks, the seconds of the last stream line and of the last command output, and the
    hung commands stopped so far; limits maps each state name and "hung" to its seconds without progress.
    """
    return None
