"""Run one phase of a plan end to end: prepare, build each stage, review, finish.

Usage:
  python3 -m pd.cli.run_phase PHASE_DIR [--repo DIR] [--table PATH] [--allow-fable] [--work DIR]

The driver's feed goes to stderr and to feed.log in its work folder, whose path is the first stderr line; the work
folder defaults to runs/<phase>/<UTC time> in the plan folder, which git ignores. When the repository tracks the
phased-delivery plugin, the run is the repository's own pd as of the phase's start commit, extracted under
runs/<phase>/plugin-<commit>; a snapshot without pd re-runs its old driver.

Exit codes: 0 built; 10 halted (the halt is in phase.json's record); 2 usage, or another build is running on the
working tree.
"""
import argparse
from functools import partial
import json
import os
import re
import sys
import tarfile
import tempfile

import pd.measure
from pd.data.files import load_json
from pd.data.plan import stage_names
from pd.data.records import pinned_start
from pd.data.settings import load_settings
from pd.effects.codex_app import hooks_warning
from pd.effects.sessions import try_lock
from pd.effects.system import Clock, Runner, Tee
from pd.rules.split import TOOLS
from pd.services import run_phase
from pd.services.run_context import context, say

PROG = "python3 -m pd.cli.run_phase"
BUILD_KEYS = {"instructions": list, "subject_suffix": str, "trailers": list, "suite": str}
OPTIONAL_KEYS = {"review_pair": (lambda v: isinstance(v, str), "a string"),
                 "test_command": (lambda v: isinstance(v, str), "a string"),
                 "test_review": (lambda v: isinstance(v, bool), "a boolean"),
                 "build_tool": (lambda v: isinstance(v, str) and v in TOOLS, " or ".join(TOOLS))}
SNAPSHOT = "PHASED_DELIVERY_SNAPSHOT"


def parse_args(argv):
    p = argparse.ArgumentParser(prog=PROG, description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("phase_dir")
    p.add_argument("--repo", default=".")
    p.add_argument("--table")
    p.add_argument("--allow-fable", action="store_true", help="lift the weekly Fable checks for this run")
    p.add_argument("--work")
    a = p.parse_args(argv)
    if not os.path.isfile(os.path.join(a.phase_dir, "phase.json")):
        p.error(f"not a phase folder (no phase.json): {a.phase_dir}")
    path = os.path.join(os.path.dirname(os.path.realpath(a.phase_dir)), "build.json")
    try:
        build = _read_build(path)
        load_settings(_toplevel(Runner(), a.repo), os.path.dirname(path))
    except (OSError, ValueError, RuntimeError) as e:
        p.error(str(e))
    return argparse.Namespace(**vars(a), build=build)


def _read_build(path):
    """build.json's keys; ValueError naming the file and the key when invalid."""
    try:
        build = load_json(path)
    except (OSError, ValueError) as e:
        raise ValueError(f"{path}: {e}") from e
    if not isinstance(build, dict):
        raise ValueError(f"{path}: not a JSON object")
    for key, kind in BUILD_KEYS.items():
        if key not in build:
            raise ValueError(f"{path}: missing key {key}")
        if not isinstance(build[key], kind) or (kind is list and not all(isinstance(x, str) for x in build[key])):
            raise ValueError(f"{path}: {key} must be " + ("a list of strings" if kind is list else "a string"))
    for key, (valid, name) in OPTIONAL_KEYS.items():
        if key in build and not valid(build[key]):
            raise ValueError(f"{path}: {key} must be {name}")
    pins = build.get("stage_pairs", {})
    if not isinstance(pins, dict) or not all(isinstance(v, str) for v in pins.values()):
        raise ValueError(f"{path}: stage_pairs must be an object of strings")
    limit = build.get("test_limit", 2)
    if type(limit) is not int or limit < 0:
        raise ValueError(f"{path}: test_limit must be an integer, 0 or above")
    return build


def _git(runner, top, *args):
    return runner.run(["git", "-C", top, *args], top)


def _toplevel(runner, repo):
    found = _git(runner, repo, "rev-parse", "--show-toplevel")
    if found.code:
        raise RuntimeError(f"git rev-parse --show-toplevel: {(found.err + found.out).strip()}")
    return found.out.strip()


def _ignore_runs(runs):
    os.makedirs(runs, exist_ok=True)
    if not os.path.exists(os.path.join(runs, ".gitignore")):
        with open(os.path.join(runs, ".gitignore"), "w") as f:
            f.write("*\n")


def _is_plugin(git, commit, path):
    if not re.search(r"(^|/)\.claude-plugin/plugin\.json$", path):
        return False
    try:
        data = json.loads(git("show", f"{commit}:{path}").out)
    except ValueError:  # another plugin's broken manifest is not ours
        return False
    return isinstance(data, dict) and data.get("name") == "phased-delivery"


def _extract(git, tree, dest):
    """Extracts whole or not at all, so an interrupted extract is never reused."""
    part = tempfile.mkdtemp(prefix=os.path.basename(dest) + ".", dir=os.path.dirname(dest))
    archive = part + ".tar"
    out = git("archive", "--format=tar", "-o", archive, tree)
    if out.code:
        print(f"{PROG}: git archive {tree}: {out.err.strip()}", file=sys.stderr)
        sys.exit(2)
    with tarfile.open(archive) as tar:
        tar.extractall(part, filter="data")
    os.remove(archive)
    os.rename(part, dest)


def _reexec_repo_plugin(runner, args, argv):
    """Replaces the process when the repository tracks the phased-delivery plugin; otherwise returns."""
    git = partial(_git, runner, _toplevel(runner, args.repo))
    stages = [load_json(os.path.join(args.phase_dir, n)) for n in stage_names(args.phase_dir)]
    commit = pinned_start(load_json(os.path.join(args.phase_dir, "phase.json"))["record"], stages) or "HEAD"
    tracked = git("ls-tree", "-r", "--name-only", commit).out.splitlines()
    found = [p for p in tracked if _is_plugin(git, commit, p)]
    if not found:
        return
    short = git("rev-parse", "--short", commit).out.strip()
    pdir = os.path.realpath(args.phase_dir)
    runs = os.path.join(os.path.dirname(pdir), "runs")
    dest = os.path.join(runs, os.path.basename(pdir), f"plugin-{short}")
    if not os.path.isdir(dest):
        _ignore_runs(runs)
        os.makedirs(os.path.dirname(dest), exist_ok=True)
        _extract(git, f"{commit}:{os.path.dirname(os.path.dirname(found[0]))}", dest)
    # -P: the current folder's own pd, if any, must not shadow the snapshot's; a snapshot from before the cutover
    # has no pd, so its old driver resumes the phase it began
    has_pd = os.path.isfile(os.path.join(dest, "pd", "cli", "run_phase.py"))
    command = ["-P", "-m", "pd.cli.run_phase"] if has_pd else [os.path.join(dest, "scripts", "run-phase.py")]
    os.execve(sys.executable, [sys.executable, *command, *argv], {**os.environ, SNAPSHOT: dest, "PYTHONPATH": dest})


def main(argv):
    args = parse_args(argv)
    runner = Runner()
    # --absolute-git-dir differs per linked worktree; exec closes the file, so the repository's pd locks again
    git_dir = _git(runner, args.repo, "rev-parse", "--absolute-git-dir").out.strip()
    lock = try_lock(os.path.join(git_dir, "phased-delivery.lock"))
    if lock is None:
        print(f"{PROG}: another build is running on the working tree {_toplevel(runner, args.repo)}", file=sys.stderr)
        return 2
    with lock:
        return _run(args, argv)


def _run(args, argv):
    snapshot = os.environ.pop(SNAPSHOT, None)  # popped so no check, suite or builder sees it
    runner = Runner(Clock())
    if not snapshot:
        _reexec_repo_plugin(runner, args, argv)
    if not args.work:
        _ignore_runs(os.path.join(os.path.dirname(os.path.realpath(args.phase_dir)), "runs"))
    ctx = context(args, runner, runner.clock, pd.measure)
    stderr = sys.stderr
    with open(os.path.join(ctx.work, "feed.log"), "a") as log:
        sys.stderr = Tee(stderr, log)
        ctx.models.say = say  # Models bound the stderr it was made with, unlabelled
        try:
            say(f"work: {ctx.work}")
            if warning := hooks_warning():
                say(warning)
            if snapshot:
                say(f"plugin: repo at {os.path.basename(snapshot).removeprefix('plugin-')}")
            return run_phase.run(ctx)
        finally:
            sys.stderr = stderr


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
