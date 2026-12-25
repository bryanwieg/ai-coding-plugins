"""Plan a change in layers: first the spec's format is checked and a reviewer judges its outcomes and decisions, then
level 1 writes plan.json, its gate and the architecture review, then level 2 writes each phase's outline, its gate and the
outline review.

Usage:
  python3 -m pd.cli.run_plan PLAN_DIR --spec PATH [--design PATH] [--repo DIR] [--size full|quick] [--table PATH]
      [--allow-fable] [--work DIR] [--report]

The driver's feed goes to stderr, whose first line is the work folder's path; the work folder defaults to runs/plan/<UTC time> in the plan folder. The planning report goes to stdout; --report prints it
from planning.json and plans nothing.

Exit codes: 0 planned; 10 halted (questions.json or planning.json's halt says why); 2 usage.
"""
import argparse
import os
import sys
import time
from types import SimpleNamespace

from pd.effects.codex_app import hooks_warning
from pd.effects.models import Models
from pd.effects.system import Tee
from pd.render.planning import planning_report
from pd.services import run_plan
from pd.services.models import MODELS_TABLE, Clock, Routing
from pd.services.plan_check import Git, Runner
from pd.services.run_context import load_json, say
from pd.services.tools import RunTools

PROG = "python3 -m pd.cli.run_plan"
PAIR_KEYS = ("plan_pair", "outline_pair")


def parse_args(argv):
    p = argparse.ArgumentParser(prog=PROG, description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("plan_dir")
    p.add_argument("--spec", required=True)
    p.add_argument("--design")
    p.add_argument("--repo", default=".")
    p.add_argument("--size", choices=("full", "quick"), default="full")
    p.add_argument("--table")
    p.add_argument("--allow-fable", action="store_true", help="lift the weekly Fable checks for this run")
    p.add_argument("--work")
    p.add_argument("--report", action="store_true", help="print the planning report and plan nothing")
    a = p.parse_args(argv)
    for name in ("models-available.json", "build.json"):
        if not os.path.isfile(os.path.join(a.plan_dir, name)):
            p.error(f"not a plan folder (no {name}): {a.plan_dir}")
    try:
        build = _read_pairs(os.path.join(a.plan_dir, "build.json"))
    except (OSError, ValueError) as e:
        p.error(str(e))
    return argparse.Namespace(**vars(a), build=build)


def _read_pairs(path):
    """build.json's keys; ValueError naming the file and the key when a pin is not a string."""
    build = load_json(path)
    if not isinstance(build, dict):
        raise ValueError(f"{path}: not a JSON object")
    for key in PAIR_KEYS:
        if not isinstance(build.get(key, ""), str):
            raise ValueError(f"{path}: {key} must be a string")
    return build


def main(argv):
    args = parse_args(argv)
    plan_dir = os.path.realpath(args.plan_dir)
    if args.report:
        print("\n".join(planning_report(plan_dir)))
        return 0
    runner = Runner(Clock())
    top = Git(args.repo, runner).toplevel()
    if top is None:
        print(f"{PROG}: not a git repository: {args.repo}", file=sys.stderr)
        return 2
    stamp = time.strftime("%Y%m%dT%H%M%SZ", time.gmtime(runner.clock.now()))
    work = args.work or os.path.join(plan_dir, "runs", "plan", stamp)
    os.makedirs(work, exist_ok=True)
    tools = RunTools(os.path.join(plan_dir, "models-available.json"), args.table or MODELS_TABLE, work, runner.clock)
    ctx = SimpleNamespace(args=args, plan_dir=plan_dir, top=top, work=work, settings=args.build, clock=runner.clock,
                          git=Git(top, runner), models=Models(runner, runner.clock, top),
                          tools=tools, routing=Routing(plan_dir, plan_dir, args.table, args.allow_fable, work, tools))
    stderr = sys.stderr
    with open(os.path.join(work, "feed.log"), "a") as log:
        sys.stderr = Tee(stderr, log)
        ctx.models.say = say  # Models bound the stderr it was made with, unlabelled
        try:
            say(f"work: {work}")
            if warning := hooks_warning():
                say(warning)
            return run_plan.run(ctx)
        finally:
            sys.stderr = stderr


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
