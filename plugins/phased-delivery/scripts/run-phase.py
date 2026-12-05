#!/usr/bin/env python3
"""Thin entry point for pd.cli.run_phase; run-phase.py PHASE_DIR [--repo DIR] [--table PATH] [--allow-fable] [--work DIR]."""

import sys

import pd_command

if __name__ == "__main__":
    sys.exit(pd_command.run("run_phase", sys.argv[1:]))
