#!/bin/sh
# stage-stats.sh [REV-RANGE]: write a Markdown report of the work each model did, from implement-in-phases commit
# trailers. Run inside the repository; REV-RANGE defaults to HEAD (use <start>..HEAD for one plan). Usage is in
# pd/cli/stage_stats.py and the report's columns are described in pd/render/stats.py; this runs the command.
set -eu
HERE=$(cd "$(dirname "$0")" && pwd)
# -P keeps the current folder, which may hold a pd/ of its own, off sys.path
PYTHONPATH="$HERE/.." exec python3 -P -m pd.cli.stage_stats "$@"
