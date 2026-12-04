"""Check a phased plan written as JSON and render its plan.md and phase.md files.

Usage:
  python3 -m pd.cli.plan_check PLAN_DIR [--repo DIR] [--spec FILE] [--design FILE] [--outline] [--phase NN]

Prints one JSON line per problem, then a summary line {errors, warnings,
rendered, quotes_checked}. Exit 0 with no error, 1 with an error, 2 for a
usage error or an unreadable spec or design.
"""

import json
import sys

from pd.services.plan_check import check


def parse(argv: list[str]) -> tuple[list[str], dict, bool]:
    """The positional arguments, the options and whether --outline was given, as plan-check.py reads them."""
    args, opts, outline = [], {"--repo": ".", "--spec": None, "--design": None, "--phase": None}, False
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


def main(argv: list[str]) -> int:
    args, opts, outline = parse(argv)
    if len(args) != 1:
        print(__doc__, file=sys.stderr)
        return 2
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
