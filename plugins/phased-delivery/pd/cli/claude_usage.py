"""Report Claude plan usage from the saved status line JSON.

Usage: claude-usage.py
       python3 -m pd.cli.claude_usage

Reads claude-usage.json from $CLAUDE_CONFIG_DIR or ~/.claude. Prints one
line and exits 0 on pace, 1 ahead of pace, 2 nearly out, or 3 with no data.
Passing an argument prints this usage and exits 4.
"""

import json
import sys

from pd.effects.system import Clock
from pd.effects.usage import saved_usage
from pd.rules.usage import usage_lines


def _verdict() -> tuple[str, int]:
    """The line and exit of the saved usage; any reading error becomes its no-data reason and exit 3."""
    try:
        data, written = saved_usage()
        return usage_lines(data.get("rate_limits") if isinstance(data, dict) else None, written, Clock().now())
    except FileNotFoundError:
        reason = "no saved Claude usage file"
    except (json.JSONDecodeError, UnicodeDecodeError, RecursionError):
        reason = "saved Claude usage file contains invalid JSON"
    except (OSError, OverflowError):
        reason = "unable to read Claude usage data"
    except ValueError as error:
        reason = str(error)
    return f"{reason}; run any Claude Code request with a status line set up", 3


def main(argv: list[str]) -> int:
    if argv:
        print(__doc__, file=sys.stderr)
        return 4
    line, code = _verdict()
    print(line)
    return code


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
