#!/usr/bin/env python3
"""Thin entry point for pd.cli.plan_check; plan-check.py PLAN_DIR [--repo DIR] [--spec FILE] [--design FILE] [--outline] [--phase NN] | --packet NN.n | --pack NN.n --base COMMIT."""

import sys

import pd_command

if __name__ == "__main__":
    sys.exit(pd_command.run("plan_check", sys.argv[1:]))
