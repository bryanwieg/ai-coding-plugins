"""Print a Markdown report of the work each model did, from implement-in-phases commit trailers.

Usage:
  python3 -m pd.cli.stage_stats [REV-RANGE]

Run inside the repository; REV-RANGE defaults to HEAD (use <start>..HEAD for one plan). Fixes match the stage of
their own Plan; commits without a Plan trailer match by stage id alone. Exit 0; a range git cannot read prints git's
error and the report of no commits.
"""

import os
import sys

from pd.services.stats import work_report


def main(argv: list[str]) -> int:
    report, err = work_report(os.getcwd(), argv[0] if argv else "HEAD")
    sys.stderr.write(err)
    sys.stdout.write(report)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
