"""The records' UTC stamp."""

import calendar
import time


def seconds_of(stamp: str) -> int:
    """Seconds since the epoch of a record's UTC stamp, such as 2026-12-05T03:03:36Z."""
    return calendar.timegm(time.strptime(stamp, "%Y-%m-%dT%H:%M:%SZ"))
