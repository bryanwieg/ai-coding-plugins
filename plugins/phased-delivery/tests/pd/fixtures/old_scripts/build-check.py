"""Runs scripts/build-check.py, so the old tests find a build-check.py beside the plan-check.py shim."""

from pathlib import Path
import runpy
import sys

SCRIPTS = Path(__file__).resolve().parents[4] / "scripts"
# scripts/stage_shape.py imports its siblings by name, which run_path does not put on sys.path
sys.path.insert(0, str(SCRIPTS))

# run_path, not a link: build-check.py loads plan-check.py from its own unresolved folder, which must stay scripts/
runpy.run_path(str(SCRIPTS / "build-check.py"), run_name="__main__")
