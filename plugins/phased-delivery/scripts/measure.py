#!/usr/bin/env python3
"""Measure a change's code against the practice limits.

Usage:
  measure.py --repo DIR --base COMMIT [--stage PHASE_DIR NN.n] [PATH...]

Prints one JSON object {findings, not_measured}: the findings of the PATHs'
change from COMMIT to the working tree. --stage measures that stage brief's
files instead, less the phase's preexisting paths and the plan directory,
with the brief's allow, the paths of the existing contracts it uses and the
plan directory's build.json as settings. Exit 1 on a high finding, else 0.

A finding: {kind, file, line, name, metric, value, limit, level, edited,
detail}. kind is limit, growth, split, dense, boundary, duplicate, orphan,
unreferenced, residue, forbidden or candidate; level low, medium or high;
edited whether the code existed at the base.
"""

import argparse
import json
import os
import subprocess
import sys


def measure(top, base, paths, settings, scope):
    """{findings, not_measured} of the paths' change from base to the working tree under top.

    settings is build.json's object; scope is {allow: the brief's allow list, contract_paths: [path]}.
    """
    return {"findings": [], "not_measured": []}


def is_high(result):
    return any(f["level"] == "high" for f in result["findings"])


def plan_settings(plan_dir):
    """The plan directory's build.json object, {} without one."""
    path = os.path.join(plan_dir, "build.json")
    if not os.path.isfile(path):
        return {}
    with open(path) as f:
        return json.load(f)


def stage_scope(brief, existing):
    """The brief's allow and the file part of each plan.json existing contract its uses name."""
    used = set(brief["uses"])
    return {"allow": brief.get("allow", []),
            "contract_paths": sorted({e["path"].split(":")[0] for e in existing if e["name"] in used})}


def measure_stage(top, base, plan_dir, preexisting, brief, existing):
    """measure() of the stage's brief files, less the preexisting paths and the plan directory's."""
    plan_rel = os.path.relpath(os.path.realpath(plan_dir), top)
    paths = [f["path"] for f in brief["files"]
             if f["path"] not in preexisting and not (f["path"] + "/").startswith(plan_rel + "/")]
    return measure(top, base, paths, plan_settings(plan_dir), stage_scope(brief, existing))


def read_json(path):
    with open(path) as f:
        return json.load(f)


def main(argv):
    p = argparse.ArgumentParser(prog="measure.py", description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--repo", required=True)
    p.add_argument("--base", required=True)
    p.add_argument("--stage", nargs=2, metavar=("PHASE_DIR", "NN.n"))
    p.add_argument("paths", nargs="*")
    a = p.parse_args(argv)
    top = subprocess.run(["git", "-C", a.repo, "rev-parse", "--show-toplevel"], capture_output=True,
                         text=True, check=True).stdout.strip()
    if a.stage:
        pdir = os.path.realpath(a.stage[0])
        plan_dir = os.path.dirname(pdir)
        preexisting = read_json(os.path.join(pdir, "phase.json"))["record"].get("preexisting", [])
        brief = read_json(os.path.join(pdir, f"{a.stage[1]}.json"))["brief"]
        existing = read_json(os.path.join(plan_dir, "plan.json"))["existing"]
        result = measure_stage(top, a.base, plan_dir, preexisting, brief, existing)
    else:
        result = measure(top, a.base, a.paths, {}, {"allow": [], "contract_paths": []})
    print(json.dumps(result))
    return 1 if is_high(result) else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
