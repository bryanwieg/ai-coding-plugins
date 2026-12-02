"""Finding, extracting and re-executing the repo's own phased-delivery plugin, for run-phase.py.

Standard library only: run-phase.py passes in what it reads with its other modules (the repo's top folder and the
phase's start commit), so loading this module runs no other plugin script a second time.
"""

import io
import json
import os
import re
import subprocess
import sys
import tarfile
import tempfile


def git(top, *args):
    return subprocess.run(["git", "-C", top, *args], capture_output=True, text=True)


def ignore_runs(runs):
    os.makedirs(runs, exist_ok=True)
    if not os.path.exists(os.path.join(runs, ".gitignore")):
        with open(os.path.join(runs, ".gitignore"), "w") as f:
            f.write("*\n")


def is_plugin(top, commit, path):
    """Whether PATH at COMMIT is the phased-delivery plugin's plugin.json."""
    if not re.search(r"(^|/)\.claude-plugin/plugin\.json$", path):
        return False
    try:
        data = json.loads(git(top, "show", f"{commit}:{path}").stdout)
    except ValueError:  # another plugin's broken manifest is not ours
        return False
    return isinstance(data, dict) and data.get("name") == "phased-delivery"


def extract(top, tree, runs, dest):
    """Extract git TREE into DEST, under RUNS, which git ignores first."""
    ignore_runs(runs)
    out = subprocess.run(["git", "-C", top, "archive", "--format=tar", tree], capture_output=True)
    if out.returncode:
        print(f"run-phase.py: git archive {tree}: {out.stderr.decode().strip()}", file=sys.stderr)
        sys.exit(2)
    os.makedirs(os.path.dirname(dest), exist_ok=True)
    part = tempfile.mkdtemp(prefix=os.path.basename(dest) + ".", dir=os.path.dirname(dest))
    with tarfile.open(fileobj=io.BytesIO(out.stdout)) as tar:
        tar.extractall(part, filter="data")
    os.rename(part, dest)  # whole or absent, so an interrupted extract is never reused


def reexec_repo_plugin(top, commit, pdir):
    """When repo TOP tracks the phased-delivery plugin at COMMIT, re-execute its run-phase.py as of COMMIT,
    extracted under the runs folder of phase folder PDIR; otherwise return."""
    tracked = git(top, "ls-tree", "-r", "--name-only", commit).stdout.splitlines()
    found = [p for p in tracked if is_plugin(top, commit, p)]
    if not found:
        return
    short = git(top, "rev-parse", "--short", commit).stdout.strip()
    runs = os.path.join(os.path.dirname(pdir), "runs")
    dest = os.path.join(runs, os.path.basename(pdir), f"plugin-{short}")
    if not os.path.isdir(dest):
        extract(top, f"{commit}:{os.path.dirname(os.path.dirname(found[0]))}", runs, dest)
    os.execve(sys.executable, [sys.executable, os.path.join(dest, "scripts", "run-phase.py"), *sys.argv[1:]],
              {**os.environ, "PHASED_DELIVERY_SNAPSHOT": dest})
