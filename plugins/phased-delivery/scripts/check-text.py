#!/usr/bin/env python3
"""Thin entry point for pd.cli.check_text; check-text.py unchanged [--base REV] | comments [--base REV] | documents."""

import sys

import pd_command

if __name__ == "__main__":
    sys.exit(pd_command.run("check_text", sys.argv[1:]))
