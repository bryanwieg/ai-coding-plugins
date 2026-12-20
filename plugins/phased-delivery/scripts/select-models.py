#!/usr/bin/env python3
"""Thin entry point for pd.cli.select_models; select-models.py AVAILABLE.json [--out models.md] [--table models.json] | available AVAILABLE.json | check MODELS_MD | route AVAILABLE.json --role ROLE [--tool claude-code|codex] ..."""

import sys

import pd_command

if __name__ == "__main__":
    sys.exit(pd_command.run("select_models", sys.argv[1:]))
