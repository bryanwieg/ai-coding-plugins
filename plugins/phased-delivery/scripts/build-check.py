#!/usr/bin/env python3
"""Thin entry point for pd.cli.build_check; build-check.py SUBCOMMAND PHASE_DIR ... (start, can-try, record, checks, reject, commit, spend, finish)."""

import sys

import pd_command

if __name__ == "__main__":
    sys.exit(pd_command.run("build_check", sys.argv[1:]))
