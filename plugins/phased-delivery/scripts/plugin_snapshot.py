"""Git and the ignored runs folder, for run-phase.py; pd.cli.run_phase re-executes the repo's own plugin.

Standard library only, so loading this module runs no other plugin script a second time.
"""

import os
import subprocess


def git(top, *args, text=True):
    return subprocess.run(["git", "-C", top, *args], capture_output=True, text=text)


def ignore_runs(runs):
    os.makedirs(runs, exist_ok=True)
    if not os.path.exists(os.path.join(runs, ".gitignore")):
        with open(os.path.join(runs, ".gitignore"), "w") as f:
            f.write("*\n")
