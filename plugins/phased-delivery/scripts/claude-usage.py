#!/usr/bin/env python3
"""Thin entry point for pd.cli.claude_usage; claude-usage.py prints one line, exit 0-3 by pace, 4 with any argument."""

import sys

import pd_command

if __name__ == "__main__":
    sys.exit(pd_command.run("claude_usage", sys.argv[1:]))
