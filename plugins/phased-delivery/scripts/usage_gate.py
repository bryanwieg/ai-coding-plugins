#!/usr/bin/env python3
"""Thin entry point for pd.cli.usage_gate; usage_gate.py [--limit PERCENT] [STREAM ...] prints one line, exit 0, 5 at or over the limit, 3 with no reading."""

import sys

import pd_command

if __name__ == "__main__":
    sys.exit(pd_command.run("usage_gate", sys.argv[1:]))
