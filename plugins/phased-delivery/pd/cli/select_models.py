"""Route calls by role and pick (a model step and an effort), and write and check models.md, from models.json.

Usage:
  python3 -m pd.cli.select_models AVAILABLE.json [--out models.md] [--table models.json]
  python3 -m pd.cli.select_models check MODELS_MD [--table models.json]
  python3 -m pd.cli.select_models available AVAILABLE.json [--table models.json]
  python3 -m pd.cli.select_models route AVAILABLE.json --role ROLE
      [--needs comprehension:N,context:N,thinking:N] [--up N | --down N]
      [--premium-cap-usd USD] [--prompt-tokens N]
      [--change-lines N] [--tool claude-code|codex] [--table models.json]

AVAILABLE.json is models-available.json, the models and thinking levels the
tool offers; the table defaults to the plugin's models.json. ROLE is one of
build, fix, pass, review, top, prepare and revise. The first form writes models.md (to stdout without
--out); check compares a models.md's Table line with the table's fingerprint;
available keeps the file's entries and adds one for each tool the table names that the file lacks,
printing the tools added; route prints one JSON line with the pick: {name, tool, model, effort, step, premium,
levels, needs, cap_tokens, cap_usd, price_in, price_out, why}, a codex pick also with price_cached_in; step 0
takes its fast row while the week's usage reading leaves room. models.md's top row shows the premium row and
names the review pick the driver takes without premium room, as the selector reads no plan's room.
Exit codes: 0 written, current or printed; 1 models.md is stale; 2 bad input;
3 table missing.
"""

import argparse
import json
import os
import subprocess
import sys

from pd.data.files import save_json
from pd.effects.system import Runner
from pd.render.models import render_models
from pd.rules import routing
from pd.rules.load import NEEDS, needs_arg
from pd.rules.split import TOOL_COMMANDS, TOOLS
from pd.rules.tiers import choose
from pd.services.models import (MODELS_TABLE, fingerprint, load_available, load_models, offered_rows,
                                pair_for, week_reading)

PROG = "python3 -m pd.cli.select_models"
VERSION_TIMEOUT = 20  # seconds a tool's --version may take
SUBCOMMANDS = ("available", "check", "route")
# the picks models.md shows: (label, role, needs); a step-0 pick is the cheaper row, as the fast one follows the week
BUILD_SHOWN = [(f"build, needs {n}", "build", dict.fromkeys(NEEDS, n)) for n in range(3)]
SHOWN = BUILD_SHOWN + [(role, role, None) for role in ("pass", "review", "top")]


def needs_value(text: str) -> dict:
    """--needs as a needs dict; argparse reports the ValueError of a malformed one."""
    given = dict(part.split(":", 1) for part in text.split(","))
    if set(given) != set(NEEDS):
        raise argparse.ArgumentTypeError(f"needs {needs_arg(dict.fromkeys(NEEDS, 'N'))}: {text}")
    return {k: int(given[k]) for k in NEEDS}


def route_options(p: argparse.ArgumentParser) -> None:
    p.add_argument("--role", required=True, choices=routing.ROLES)
    p.add_argument("--needs", type=needs_value, default=dict(routing.NO_NEEDS))
    steps = p.add_mutually_exclusive_group()
    steps.add_argument("--up", type=int, default=0)
    steps.add_argument("--down", type=int, default=0)
    p.add_argument("--premium-cap-usd", type=float, default=0.0)
    p.add_argument("--prompt-tokens", type=int, default=0)
    p.add_argument("--change-lines", type=int, default=0)
    p.add_argument("--tool", choices=TOOLS, default=TOOLS[0])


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


def picks_of(rows: list[dict], shown: list[tuple]) -> dict:
    return {label: top_pick(rows) if role == "top" else choose(rows, role, needs,
                                                               routing.request(role, needs, {}, 0.0), False)
            for label, role, needs in shown}


def top_pick(rows: list[dict]) -> tuple[dict, str]:
    """models.md's top row: the premium row the driver takes while the plan's weekly premium share has room, its
    why naming the review pick the driver takes otherwise; the review pick alone when no premium row is offered.
    The selector reads no plan's room, so the row does not say whether there is any."""
    spare, _ = choose(rows, "top", None, routing.request("top", None, {}, 0.0), False)
    premium, _ = choose(rows, "top", None, routing.request("top", None, {}, 1.0), False)
    if not premium["premium"]:
        return spare, "top: no premium row is offered, the review pick"
    return premium, ("top: the highest-rated premium row while the plan's weekly premium share has room, else the "
                     f"review pick, {spare['model']} {spare['effort']}")


def other_tools(args: argparse.Namespace) -> dict:
    """{tool: (offered rows, build picks)} of each tool but claude-code that the file has an entry for and the
    table names a row of."""
    named = {r["tool"] for r in load_models(args.table)["candidates"]}
    tools = [e["tool"] for e in load_available(args.path)["tools"] if e["tool"] in named - {TOOLS[0]}]
    rows_of = {tool: offered_rows(args.path, args.table, tool) for tool in tools}
    return {tool: (rows, picks_of(rows, BUILD_SHOWN)) for tool, rows in rows_of.items()}


def write(args: argparse.Namespace) -> int:
    rows = offered_rows(args.path, args.table)
    text = render_models(rows, fingerprint(load_models(args.table)), picks_of(rows, SHOWN), other_tools(args))
    if args.out is None:
        sys.stdout.write(text)
        return 0
    with open(args.out, "w", encoding="utf-8") as out:
        out.write(text)
    return 0


def check(args: argparse.Namespace) -> int:
    with open(args.path, encoding="utf-8") as source:
        lines = source.read().splitlines()
    current = f"Table: {fingerprint(load_models(args.table))}"
    if current in lines:
        return 0
    print(f"{args.path} does not match {current}; rerun {PROG}", file=sys.stderr)
    return 1


def route(args: argparse.Namespace) -> int:
    steps = {k: getattr(args, k) for k in routing.STEP_KEYS}
    asked = routing.request(args.role, args.needs, steps, args.premium_cap_usd)
    rows = offered_rows(args.path, args.table, args.tool)
    print(json.dumps(pair_for(rows, asked["role"], asked["needs"], asked, week_reading([]))))
    return 0


def tool_version(tool: str) -> str:
    """What the tool's command prints for --version; `unknown` when it cannot be run or prints nothing."""
    try:
        done = Runner().run([TOOL_COMMANDS[tool], "--version"], os.getcwd(), stdin="", timeout=VERSION_TIMEOUT)
    except (OSError, subprocess.TimeoutExpired):
        return "unknown"
    return (done.out.strip() if done.code == 0 else "") or "unknown"


def tool_entry(tool: str, rows: list[dict], table: str) -> dict:
    """The models-available.json entry of tool built from its rows of the models table at table."""
    models = list(dict.fromkeys(r["model"] for r in rows))
    return {"tool": tool, "tool_version": tool_version(tool),
            "looked_up_from": f"the {tool} rows of the models table {os.path.basename(table)}, by `{PROG} available`",
            "subagent_model_choice": "allowed",
            "models": [{"id": m, "efforts": list(dict.fromkeys(r["effort"] for r in rows if r["model"] == m))}
                       for m in models]}


def available(args: argparse.Namespace) -> int:
    rows = load_models(args.table)["candidates"]
    held = load_available(args.path)["tools"] if os.path.exists(args.path) else []
    lacking = [t for t in dict.fromkeys(r["tool"] for r in rows) if t not in {e["tool"] for e in held}]
    if lacking:
        added = [tool_entry(t, [r for r in rows if r["tool"] == t], args.table) for t in lacking]
        save_json(args.path, {"tools": held + added})
        print("\n".join(lacking))
    return 0


COMMANDS = {"": write, "available": available, "check": check, "route": route}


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
