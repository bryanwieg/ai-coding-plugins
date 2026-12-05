"""Route calls by tier, and write and check models.md, from models.json.

Usage:
  python3 -m pd.cli.select_models AVAILABLE.json [--out models.md] [--table models.json]
  python3 -m pd.cli.select_models check MODELS_MD [--table models.json]
  python3 -m pd.cli.select_models route AVAILABLE.json --role ROLE
      [--needs coding:N,comprehension:N,context:N,thinking:N] [--up N | --down N]
      [--last MODEL:EFFORT] [--premium-cap-usd USD] [--prompt-tokens N]
      [--change-lines N] [--table models.json]

AVAILABLE.json is models-available.json, the models and thinking levels the
tool offers; the table defaults to the plugin's models.json. ROLE is one of
build, fix, pass, review, top, prepare and revise; --last names the row of the
stage's last builder. The first form writes models.md (to stdout without
--out); check compares a models.md's Table line with the table's fingerprint;
route prints one JSON line with the pick: {model, effort, tier, premium, why}.
Exit codes: 0 written, current or printed; 1 models.md is stale; 2 bad input;
3 table missing.
"""

import argparse
import json
import os
import sys
import time

from pd.render.models import render_models
from pd.rules import routing
from pd.rules.load import NEEDS, needs_arg
from pd.rules.tiers import choose, tier0_fast
from pd.services.models import MODELS_TABLE, fingerprint, load_models, offered_rows, week_reading

PROG = "python3 -m pd.cli.select_models"
SUBCOMMANDS = ("check", "route")


def needs_value(text: str) -> dict:
    """--needs as a needs dict; argparse reports the ValueError of a malformed one."""
    given = dict(part.split(":", 1) for part in text.split(","))
    if set(given) != set(NEEDS):
        raise argparse.ArgumentTypeError(f"needs {needs_arg(dict.fromkeys(NEEDS, 'N'))}: {text}")
    return {k: int(given[k]) for k in NEEDS}


def last_value(text: str) -> dict:
    model, _, effort = text.partition(":")
    if not model or not effort:
        raise argparse.ArgumentTypeError(f"needs MODEL:EFFORT: {text}")
    return {"model": model, "effort": effort}


def route_options(p: argparse.ArgumentParser) -> None:
    p.add_argument("--role", required=True, choices=routing.ROLES)
    p.add_argument("--needs", type=needs_value)
    steps = p.add_mutually_exclusive_group()
    steps.add_argument("--up", type=int, default=0)
    steps.add_argument("--down", type=int, default=0)
    p.add_argument("--last", type=last_value)
    p.add_argument("--premium-cap-usd", type=float, default=0.0)
    p.add_argument("--prompt-tokens", type=int, default=0)
    p.add_argument("--change-lines", type=int, default=0)


def parser(cmd: str) -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog=f"{PROG} {cmd}".strip(), description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("path")
    p.add_argument("--table", default=MODELS_TABLE)
    if cmd == "route":
        route_options(p)
    elif not cmd:
        p.add_argument("--out")
    return p


def write(args: argparse.Namespace) -> int:
    text = render_models(offered_rows(args.path, args.table), fingerprint(load_models(args.table)), {})
    if args.out is None:
        sys.stdout.write(text)
        return 0
    with open(args.out, "w", encoding="utf-8") as out:
        out.write(text)
    return 0


def check(args: argparse.Namespace) -> int:
    with open(args.path, encoding="utf-8") as source:
        lines = source.read().splitlines()
    return 0 if f"Table: {fingerprint(load_models(args.table))}" in lines else 1


def route(args: argparse.Namespace) -> int:
    steps = {**{k: getattr(args, k) for k in routing.STEP_KEYS}, **({"last": args.last} if args.last else {})}
    asked = routing.request(args.role, args.needs, steps, args.premium_cap_usd)
    used, resets_at = week_reading([])
    pick, why = choose(offered_rows(args.path, args.table), asked["role"], asked["needs"], asked,
                       tier0_fast(used, resets_at, time.time()))
    print(json.dumps({"model": pick["tool_model"], "effort": pick["effort"], "tier": pick["tier"],
                      "premium": pick["premium"], "why": why}))
    return 0


COMMANDS = {"": write, "check": check, "route": route}


def main(argv: list[str]) -> int:
    if not argv:
        print(__doc__, file=sys.stderr)
        return 2
    cmd = argv[0] if argv[0] in SUBCOMMANDS else ""
    args = parser(cmd).parse_args(argv[1:] if cmd else argv)
    if not os.path.isfile(args.table):
        print(f"models table not found: {args.table}", file=sys.stderr)
        return 3
    try:
        return COMMANDS[cmd](args)
    except (OSError, ValueError) as error:
        print(f"bad input: {error}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
