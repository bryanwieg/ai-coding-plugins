"""Hold a branch to its allowance of new test cases.

Usage:
  case-gate.py check --base REV [--head REV] [--repo DIR]
  case-gate.py hook

check  counts the surviving new test cases of --head (by default HEAD) against
       its merge base with --base, in the repository holding --repo (by
       default the current folder). Exit 0 within the allowance; 1 over it,
       with a line for each excess; 2 when the cases cannot be counted.
hook   reads a PreToolUse event for Bash as JSON on stdin and prints the
       denial of a git commit over the allowance as JSON, or a warning when
       there is no branch to compare it with, else nothing. Exit 0.
"""

import argparse
import json
import sys

from pd.effects.system import Git, Runner
from pd.rules.case_limit import branch_refusals
from pd.services.branch_cases import phase_charges
from pd.services.commit_preview import hook_decision


def parse_args(argv: list[str]) -> argparse.Namespace:
    p = argparse.ArgumentParser(prog="case-gate.py", description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="cmd", required=True)
    check = sub.add_parser("check")
    check.add_argument("--base", required=True, metavar="REV")
    check.add_argument("--head", default="HEAD", metavar="REV")
    check.add_argument("--repo", default=".", metavar="DIR")
    sub.add_parser("hook")
    return p.parse_args(argv)


def _commit(git: Git, rev: str) -> str:
    # resolved here, as a revision that starts with a dash would reach git log as an option
    return git.output("rev-parse", "--verify", "--end-of-options", f"{rev}^{{commit}}").strip()


def cmd_check(a: argparse.Namespace) -> int:
    runner = Runner()
    try:
        top = Git(a.repo, runner).toplevel()
        if top is None:
            raise RuntimeError(f"--repo {a.repo} is in no git repository")
        git = Git(top, runner)
        lines = branch_refusals(phase_charges(git, _commit(git, a.base), _commit(git, a.head)))
    except (OSError, RuntimeError, ValueError) as error:
        print(f"test cases not counted: {error}", file=sys.stderr)
        return 2
    for line in lines:
        print(line)
    return 1 if lines else 0


def cmd_hook(_: argparse.Namespace) -> int:
    try:
        event = json.load(sys.stdin.buffer)
        if not isinstance(event, dict):
            raise ValueError("not a JSON object")
    except (ValueError, RecursionError) as error:
        print(f"case-gate.py: the hook event on stdin is unreadable, so nothing was checked: {error}", file=sys.stderr)
        return 0
    cwd = event.get("cwd")
    folder = cwd if isinstance(cwd, str) else ""
    answer = hook_decision({**event, "cwd": folder}, Git(folder, Runner()))
    if answer:
        print(json.dumps(answer))
    return 0


COMMANDS = {"check": cmd_check, "hook": cmd_hook}


def main(argv: list[str]) -> int:
    a = parse_args(argv)
    return COMMANDS[a.cmd](a)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
