#!/bin/sh
set -eu
HERE=$(cd "$(dirname "$0")" && pwd)
# -P keeps the current folder, which may hold a pd/ of its own, off sys.path
PYTHONPATH="$HERE/.." exec python3 -P -m pd.cli.stage_stats "$@"
