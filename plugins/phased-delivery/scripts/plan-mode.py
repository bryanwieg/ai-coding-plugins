#!/usr/bin/env python3
"""Thin entry point for pd.cli.plan_mode; plan-mode.py sketch|locate|score|rescore PATH [--repo DIR]."""

import sys

import pd_command

if __name__ == "__main__":
    sys.exit(pd_command.run("plan_mode", sys.argv[1:]))
