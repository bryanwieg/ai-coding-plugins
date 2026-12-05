#!/usr/bin/env python3
"""Thin entry point for pd.cli.audit; audit.py --repo DIR [--hotspots N] [--review --available PATH] [--out PATH]."""

import sys

import pd_command

if __name__ == "__main__":
    sys.exit(pd_command.run("audit", sys.argv[1:]))
