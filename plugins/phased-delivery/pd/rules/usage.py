"""claude_usage's verdict on the saved status line's usage windows."""

import datetime

NEARLY_OUT = 90.0
AHEAD_POINTS = 10.0
FIVE_HOUR_AHEAD = 80.0
# rate_limits key: (name, length in seconds), in the line's order
WINDOWS = {"five_hour": ("5h window", 5 * 60 * 60), "seven_day": ("weekly", 7 * 24 * 60 * 60)}
STATUS = ("on pace", "ahead of pace", "nearly out")


def _utc(stamp: float) -> str:
    return f"{datetime.datetime.fromtimestamp(stamp, datetime.timezone.utc):%Y-%m-%d %H:%M} UTC"


def _valid(used, resets) -> bool:
    return (type(used) in (int, float) and used >= 0
            and type(resets) in (int, float) and -float("inf") < resets < float("inf"))


def _window(key: str, window, now: float) -> tuple[str, int] | None:
    """(description, level) of one window, None once it has reset by now; ValueError naming it when invalid."""
    name, length = WINDOWS[key]
    fields = window if isinstance(window, dict) else {}
    used, resets = fields.get("used_percentage"), fields.get("resets_at")
    if not _valid(used, resets):
        raise ValueError(f"invalid {name} data")
    if resets <= now:
        return None
    pace, ahead = "", used >= FIVE_HOUR_AHEAD
    if key == "seven_day":
        elapsed = min(100, max(0, 100 * (1 - (resets - now) / length)))
        pace, ahead = f", {elapsed:.0f}% of window elapsed", used - elapsed >= AHEAD_POINTS
    level = 2 if used >= NEARLY_OUT else int(ahead)
    return f"{name} {used:g}% used{pace} (resets {_utc(resets)})", level


def usage_lines(limits: dict, written: float, now: float) -> tuple[str, int]:
    """The line and exit of the rate_limits object limits, saved at written: 0 on pace, 1 ahead, 2 nearly out.

    ValueError naming the bad window, or when no window is active at now."""
    if not isinstance(limits, dict):
        raise ValueError("missing or invalid rate_limits")
    found = [_window(key, limits[key], now) for key in WINDOWS if key in limits]
    windows = [w for w in found if w is not None]
    if not windows:
        raise ValueError("no active Claude usage windows")
    result = max(level for _, level in windows)
    return "; ".join([*(text for text, _ in windows), f"as of {_utc(written)}", STATUS[result]]), result
