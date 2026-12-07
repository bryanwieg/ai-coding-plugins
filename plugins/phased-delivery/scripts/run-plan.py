#!/usr/bin/env python3
"""Thin entry point for pd.cli.run_plan; run-plan.py PLAN_DIR --spec PATH [--design PATH] [--repo DIR] [--size full|quick] [--table PATH] [--allow-fable] [--work DIR] [--report]."""

import sys

import pd_command

if __name__ == "__main__":
    sys.exit(pd_command.run("run_plan", sys.argv[1:]))
