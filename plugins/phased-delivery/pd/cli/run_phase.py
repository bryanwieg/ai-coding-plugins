"""Run one phase of a plan end to end: prepare, build each stage, review, finish.

Usage:
  python3 -m pd.cli.run_phase PHASE_DIR [--repo DIR] [--table PATH] [--allow-fable] [--work DIR]

Exit codes: 0 built; 10 halted (the halt is in phase.json's record); 2 usage.
"""
import argparse
import sys

from pd.services import run_phase


def parse_args(argv):
    p = argparse.ArgumentParser(prog="python3 -m pd.cli.run_phase", description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("phase_dir")
    p.add_argument("--repo", default=".")
    p.add_argument("--table")
    p.add_argument("--allow-fable", action="store_true", help="lift the weekly Fable checks for this run")
    p.add_argument("--work")
    return p.parse_args(argv)


def main(argv):
    return run_phase.run(parse_args(argv))


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
