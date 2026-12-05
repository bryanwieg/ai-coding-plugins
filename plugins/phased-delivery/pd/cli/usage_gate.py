"""Keep model calls under a share of Claude's usage windows.

Usage:
  python3 -m pd.cli.usage_gate [--limit PERCENT] [STREAM ...]

Reads the newest usage reading of the saved status line and the STREAM files' rate-limit events. Prints one line;
exit 0 under PERCENT (default 95) in both windows, 5 at or over it in a live window, 3 with no reading.
"""

import argparse
import datetime
import sys

from pd.effects.system import Clock
from pd.effects.usage import LIMIT, newest, over


def main(argv: list[str]) -> int:
    p = argparse.ArgumentParser(description="Keep model calls under a share of Claude's usage windows.")
    p.add_argument("--limit", type=float, default=LIMIT)
    p.add_argument("streams", nargs="*")
    a = p.parse_args(argv)
    if newest(a.streams) is None:
        print("no Claude usage reading")
        return 3
    hit = over(a.streams, a.limit, Clock().now())
    if hit:
        at = datetime.datetime.fromtimestamp(hit[2], datetime.timezone.utc)
        print(f"{hit[0]} {hit[1]:g}% used, at or over {a.limit:g}%; resets {at:%Y-%m-%d %H:%M} UTC")
        return 5
    print(f"under {a.limit:g}% in both windows")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
