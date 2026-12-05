"""Report Claude plan usage from the saved status line JSON.

Usage: claude-usage.py
       python3 -m pd.cli.claude_usage

Reads claude-usage.json from $CLAUDE_CONFIG_DIR or ~/.claude. Prints one
line and exits 0 on pace, 1 ahead of pace, 2 nearly out, or 3 with no data.
Passing an argument prints this usage and exits 4.
"""

import sys


def main(argv: list[str]) -> int:
    if argv:
        print(__doc__, file=sys.stderr)
        return 4
    # shortcut: no reading yet; 03.3 reads pd.effects.usage.saved_usage and prints pd.rules.usage.usage_lines
    raise NotImplementedError("pd.cli.claude_usage")


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
