"""Runs scripts/build-check.py, so the old tests find a build-check.py beside the plan-check.py shim."""

from pathlib import Path
import runpy

# run_path, not a link: build-check.py loads plan-check.py from its own unresolved folder, which must stay scripts/
runpy.run_path(str(Path(__file__).resolve().parents[4] / "scripts" / "build-check.py"), run_name="__main__")
