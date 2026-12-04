"""Check a phased plan written as JSON and render its plan.md and phase.md files.

Usage:
  python3 -m pd.cli.plan_check PLAN_DIR [--repo DIR] [--spec FILE] [--design FILE] [--outline] [--phase NN]
  python3 -m pd.cli.plan_check PLAN_DIR [--repo DIR] --packet NN.n
  python3 -m pd.cli.plan_check PLAN_DIR [--repo DIR] --pack NN.n[,NN.n...] --base COMMIT
  python3 -m pd.cli.plan_check PLAN_DIR [--repo DIR] --relocate NN --base COMMIT

Prints one JSON line per problem, then a summary line {errors, warnings,
rendered, quotes_checked}. Exit 0 with no error, 1 with an error, 2 for a
usage error or an unreadable spec or design. --packet and --pack print a
stage's packet or the stages' context pack; --relocate rewrites the moved
citations of a phase's stages, printing each.
"""

import json
import sys

from pd.services.pack import pack
from pd.services.packet import packet, relocate
from pd.services.plan_check import check


def parse(argv: list[str]) -> tuple[list[str], dict, bool]:
    """The positional arguments, the options and whether --outline was given, as plan-check.py reads them."""
    args, opts, outline = [], {"--repo": ".", "--spec": None, "--design": None, "--phase": None, "--packet": None,
                           "--pack": None, "--base": None, "--relocate": None}, False
    rest = list(argv)
    while rest:
        word = rest.pop(0)
        if word in opts and rest:
            opts[word] = rest.pop(0)
        elif word == "--outline":
            outline = True
        else:
            args.append(word)
    return args, opts, outline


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


def main(argv: list[str]) -> int:
    args, opts, outline = parse(argv)
    if len(args) != 1:
        print(__doc__, file=sys.stderr)
        return 2
    if any(opts[k] is not None for k in ("--relocate", "--pack", "--packet")):
        return printed(args[0], opts)
    docs = {"spec": opts["--spec"], "design": opts["--design"]}
    try:
        checked = check(args[0], opts["--repo"], docs, outline, opts["--phase"])
    except OSError as e:
        print(e, file=sys.stderr)
        return 2
    errors = [x for x in checked.problems if x["level"] == "error"]
    for x in checked.problems:
        print(json.dumps(x))
    print(json.dumps({"summary": {"errors": len(errors), "warnings": len(checked.problems) - len(errors),
                                  "rendered": checked.rendered, "quotes_checked": checked.quotes}}))
    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
