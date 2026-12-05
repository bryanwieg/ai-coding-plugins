"""Runs a pd command for the old command scripts, whose module bodies old scripts still load until the cutover."""

import importlib
import os
import sys

PLUGIN = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def run(name, argv):
    """pd.cli.NAME's main(ARGV), with the plugin folder on sys.path so pd imports."""
    sys.path.insert(0, PLUGIN)
    return importlib.import_module(f"pd.cli.{name}").main(argv)
