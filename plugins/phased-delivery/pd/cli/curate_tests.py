"""Judge a repository's existing tests and delete the whole tests that fail the value rules.

Usage:
  python3 -m pd.cli.curate_tests --repo DIR --available PATH [-- PATH ...]

Judges the tracked test files of DIR, and each PATH, a tracked file relative to DIR that the project's suite or CI
runs as a test under a name that does not show it. PATH of --available is models-available.json, the models each tool
offers. Prints the tests removed, the files not judged and the removals refused, each with its reason, and where the
records of the calls are. Deletes in DIR's working tree only: it makes no branch or commit and runs no test.

Exit codes: 0 the run completed; 2 invalid input or a failed run.
"""

import argparse
import os
import sys


def parse_args(argv: list[str]) -> argparse.Namespace:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--repo", required=True)
    p.add_argument("--available", required=True)
    p.add_argument("paths", nargs="*", metavar="PATH")
    return p.parse_args(argv)


def main(argv: list[str]) -> int:
    parse_args(argv)
    print(f"{os.path.basename(sys.argv[0])}: test curation is not available yet", file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
