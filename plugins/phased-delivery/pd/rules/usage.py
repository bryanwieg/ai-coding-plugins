"""claude_usage's verdict on the saved status line's usage windows."""

import datetime
import re

from pd.rules.tiers import week_left

NEARLY_OUT = 90.0
AHEAD_POINTS = 10.0
FIVE_HOUR_AHEAD = 80.0
# rate_limits key: name, in the line's order
WINDOWS = {"five_hour": "5h window", "seven_day": "weekly"}
STATUS = ("on pace", "ahead of pace", "nearly out")
# `claude -p /usage` lines: "Current week (all models): 36% used · day 5 of 7 · resets Dec 10, 12pm (UTC)"
SCREEN_LINE = re.compile(r"^Current (session|week \(all models\)|week \(Fable\)): (\d+(?:\.\d+)?)% used"
                         r"(?: · [^·]*)*?(?: · resets (.+) \(UTC\))?$")
SCREEN_KEYS = {"session": "five_hour", "week (all models)": "seven_day", "week (Fable)": "fable_week"}


def _utc(stamp: float) -> str:
    return f"{datetime.datetime.fromtimestamp(stamp, datetime.UTC):%Y-%m-%d %H:%M} UTC"


def _valid(used, resets) -> bool:
    return (type(used) in (int, float) and used >= 0
            and type(resets) in (int, float) and -float("inf") < resets < float("inf"))


def _window(key: str, window, now: float) -> tuple[str, int] | None:
    """(description, level) of one window, None once it has reset by now; ValueError naming it when invalid."""
    name = WINDOWS[key]
    fields = window if isinstance(window, dict) else {}
    used, resets = fields.get("used_percentage"), fields.get("resets_at")
    if not _valid(used, resets):
        raise ValueError(f"invalid {name} data")
    if resets <= now:
        return None
    pace, ahead = "", used >= FIVE_HOUR_AHEAD
    if key == "seven_day":
        elapsed = 100 * (1 - week_left(resets, now))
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


def _reset_time(text: str, now: float) -> float | None:
    """The UTC time of a /usage reset like 'Dec 10, 12pm' or 'Dec 10, 12:30pm', in the year that puts it at or after
    a day before now; None when it does not parse."""
    year = datetime.datetime.fromtimestamp(now, datetime.UTC).year
    for shape in ("%Y %b %d, %I%p", "%Y %b %d, %I:%M%p"):
        for y in (year, year + 1):
            try:
                at = datetime.datetime.strptime(f"{y} {text}", shape).replace(tzinfo=datetime.UTC)
            except ValueError:
                break
            if at.timestamp() >= now - 86400:
                return at.timestamp()
    return None


def usage_screen(text: str, now: float) -> dict:
    """{five_hour|seven_day|fable_week: (percent used, resets_at or None)} from `claude -p /usage`'s text; {} when it
    holds none of those lines (an old CLI, nonessential traffic off, a failed load)."""
    found = {}
    for line in text.splitlines():
        match = SCREEN_LINE.match(line.strip())
        if match:
            meter, used, resets = match.groups()
            found[SCREEN_KEYS[meter]] = (float(used), _reset_time(resets, now) if resets else None)
    return found
