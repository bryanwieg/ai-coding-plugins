"""Runs pd.cli.plan_check as plan-check.py, so the old tests' process scenarios run against pd."""

from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[4]))

from pd.cli.plan_check import main  # noqa: E402  the plugin folder is on sys.path only from here

if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
