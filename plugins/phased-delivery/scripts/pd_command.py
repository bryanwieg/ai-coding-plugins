import importlib
import os
import sys

PLUGIN = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def run(name, argv):
    sys.path.insert(0, PLUGIN)
    return importlib.import_module(f"pd.cli.{name}").main(argv)
