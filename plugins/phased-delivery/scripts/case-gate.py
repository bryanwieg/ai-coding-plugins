#!/usr/bin/env python3
"""Thin entry point for pd.cli.case_gate; case-gate.py check --base REV [--head REV] [--repo DIR] | hook."""

import sys

import pd_command

if __name__ == "__main__":
    sys.exit(pd_command.run("case_gate", sys.argv[1:]))
