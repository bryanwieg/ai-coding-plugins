"""claude_usage's verdict on the saved status line's usage windows."""


def usage_lines(limits: dict, written: float, now: float) -> tuple[str, int]:
    """The line and exit of the rate_limits object limits, saved at written: 0 on pace, 1 ahead, 2 nearly out.

    ValueError naming the bad window, or when no window is active at now."""
    del limits, written, now  # mock until 03.3 fills it; the audit holds pd to no unused parameter
    raise NotImplementedError("pd.rules.usage.usage_lines")
