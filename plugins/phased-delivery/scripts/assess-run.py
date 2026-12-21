#!/usr/bin/env python3
"""Thin entry point for pd.cli.assess_run; assess-run.py PLAN_DIR [--repo DIR] [--transcripts DIR] [--codex-sessions DIR] | --fable-rates [--plans DIR]."""

import sys

import pd_command

if __name__ == "__main__":
    sys.exit(pd_command.run("assess_run", sys.argv[1:]))
