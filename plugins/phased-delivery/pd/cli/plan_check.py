"""Check a phased plan written as JSON and render its plan.md and phase.md files.

Usage:
  python3 -m pd.cli.plan_check PLAN_DIR [--repo DIR] [--spec FILE] [--design FILE] [--outline] [--phase NN]
  python3 -m pd.cli.plan_check PLAN_DIR [--repo DIR] [--spec FILE] [--design FILE] --plan-only
  python3 -m pd.cli.plan_check PLAN_DIR [--repo DIR] [--spec FILE] [--design FILE] --outline-phase NN
  python3 -m pd.cli.plan_check PLAN_DIR [--repo DIR] --packet NN.n
  python3 -m pd.cli.plan_check PLAN_DIR [--repo DIR] --pack NN.n[,NN.n...] --base COMMIT
  python3 -m pd.cli.plan_check PLAN_DIR [--repo DIR] --relocate NN --base COMMIT

Prints one JSON line per problem or needs line, then a summary line {errors,
warnings, rendered, quotes_checked, tiers}. Exit 0 with no error, 1 with an error, 2 for a
usage error or an unreadable spec or design. --plan-only checks plan.json
alone; --outline-phase checks plan.json and phase NN's outline. --packet and --pack print a
stage's packet or the stages' context pack; --relocate rewrites the moved
citations of a phase's stages, printing each.
"""

import json
import sys

from pd.services.pack import pack
from pd.services.packet import packet, relocate
from pd.services.plan_check import check, check_outline_phase, check_plan, summary


def parse(argv: list[str]) -> tuple[list[str], dict, dict]:
    """The positional arguments, the options and the flags --outline and --plan-only, as plan-check.py reads them."""
    args, opts, flags = [], {"--repo": ".", "--spec": None, "--design": None, "--phase": None, "--packet": None,
                             "--pack": None, "--base": None, "--relocate": None, "--outline-phase": None}, \
        {"--outline": False, "--plan-only": False}
    rest = list(argv)
    while rest:
        word = rest.pop(0)
        if word in opts and rest:
            opts[word] = rest.pop(0)
        elif word in flags:
            flags[word] = True
        else:
            args.append(word)
    return args, opts, flags


def printed(plan_dir: str, opts: dict) -> int:
    """--relocate, --pack or --packet, which print and check nothing; the exit status."""
    if opts["--relocate"] is not None:
        code, out, err = relocate(plan_dir, opts["--relocate"], opts["--repo"], opts["--base"])
        print("".join(f"{x}\n" for x in out), end="")
        print("".join(f"{x}\n" for x in err), end="", file=sys.stderr)
        return code
    if opts["--pack"] is not None and opts["--base"] is None:
        print("--pack needs --base COMMIT", file=sys.stderr)
        return 2
    try:
        text = (pack(plan_dir, opts["--pack"].split(","), opts["--repo"], opts["--base"]) if opts["--pack"] is not None
                else packet(plan_dir, opts["--packet"], opts["--repo"]))
    except (OSError, ValueError) as e:
        print(e, file=sys.stderr)
        return 2
    if text is None:
        print(f"--packet {opts['--packet']} is not a stage of the plan", file=sys.stderr)
        return 2
    print(text, end="")
    return 0


def checked_plan(plan_dir: str, opts: dict, flags: dict):
    """The check the options ask for; OSError as check."""
    docs = {"spec": opts["--spec"], "design": opts["--design"]}
    if opts["--outline-phase"] is not None:
        return check_outline_phase(plan_dir, opts["--repo"], docs, opts["--outline-phase"])
    if flags["--plan-only"]:
        return check_plan(plan_dir, opts["--repo"], docs)
    return check(plan_dir, opts["--repo"], docs, flags["--outline"], opts["--phase"])


def main(argv: list[str]) -> int:
    args, opts, flags = parse(argv)
    if len(args) != 1:
        print(__doc__, file=sys.stderr)
        return 2
    if any(opts[k] is not None for k in ("--relocate", "--pack", "--packet")):
        return printed(args[0], opts)
    try:
        checked = checked_plan(args[0], opts, flags)
    except OSError as e:
        print(e, file=sys.stderr)
        return 2
    found = summary(checked)
    for x in checked.problems:
        print(json.dumps(x))
    print(json.dumps({"summary": found}))
    return 1 if found["errors"] else 0

if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
