"""Estimate how much planning a change needs: direct, quick or full.

Usage:
  python3 -m pd.cli.plan_mode sketch SKETCH.json [--repo DIR]
  python3 -m pd.cli.plan_mode locate TERMS.json [--repo DIR]
  python3 -m pd.cli.plan_mode score FORM.json [--repo DIR]
  python3 -m pd.cli.plan_mode rescore PLAN_DIR [--repo DIR]
  python3 -m pd.cli.plan_mode light FORM.json PLAN_DIR [--repo DIR]

sketch prints the lowest and highest score a sketch allows; locate the files
that mention each term; score checks a form and prints its mode; rescore
scores a written plan (see skills/plan-in-phases/mode-guide.md); light writes
a one-stage plan from a form into PLAN_DIR, which holds build.json and
models-available.json but no plan.json. Prints one JSON line per problem, then
a summary line. In Codex, sketch warns on stderr when
the app server cannot confirm hook status. Exit 0 with no error, 1 with an
error, 2 for a usage error or an unreadable file; light also exits 2 for a
missing build.json or models-available.json and an existing plan.json.
"""

import json
import os
import sys

from pd.data.files import load_json
from pd.effects.codex_app import hooks_warning
from pd.rules.mode import MAX_FILES_PER_TERM, MAX_TERMS, bounds, score
from pd.services.light_plan import write_light_plan
from pd.services.mode import check_form, locate, rescore, schema_problems, with_reach

COMMANDS = ("sketch", "locate", "score", "rescore")
EMPTY = {"mode": None, "total": None, "parts": [], "reasons": []}


def parse(argv: list[str]) -> tuple[list[str], str]:
    args, repo, rest = [], ".", list(argv)
    while rest:
        word = rest.pop(0)
        if word == "--repo" and rest:
            repo = rest.pop(0)
        else:
            args.append(word)
    return args, repo


def printed(problems: list[dict], summary: dict) -> None:
    for p in problems:
        print(json.dumps(p))
    print(json.dumps({"summary": summary}))


def rescored(plan_dir: str, repo: str) -> int:
    try:
        summary = rescore(plan_dir, repo)
    except (OSError, ValueError, KeyError) as e:
        print(f"cannot read the plan (run plan-check.py --outline first): {e!r}", file=sys.stderr)
        return 2
    printed([], summary)
    return 0


def located(terms: dict, repo: str, path: str) -> int:
    problems = []
    if len(terms["terms"]) > MAX_TERMS:
        problems = [{"where": "/terms", "kind": "limit", "msg": f"at most {MAX_TERMS} terms", "level": "error"}]
    printed(problems, {"located": [] if problems else locate(terms, repo, os.path.abspath(path))})
    return 1 if problems else 0


def scored(form: dict, repo: str, path: str) -> dict:
    parts = with_reach(form, repo, os.path.abspath(path))
    mode, total, rows, reasons = score(parts, form["open_questions"], form["unresolved"])
    shown = [{**r, "reach_files": p["reach"][:MAX_FILES_PER_TERM]} for r, p in zip(rows, parts)]
    return {"mode": mode, "total": total, "parts": shown, "reasons": reasons}


def estimated(cmd: str, form: dict, repo: str, path: str) -> int:
    problems = check_form(form, repo, cmd == "sketch")
    errors = any(p["level"] == "error" for p in problems)
    summary = EMPTY
    if not errors and cmd == "sketch":
        summary = bounds(form, with_reach(form, repo, os.path.abspath(path)))
    elif not errors:
        summary = scored(form, repo, path)
    printed(problems, summary)
    return 1 if errors else 0


def lightened(form_path: str, plan_dir: str, repo: str) -> int:
    try:
        problems, phase_dir = write_light_plan(load_json(form_path), plan_dir, repo)
    except (OSError, ValueError) as e:
        print(f"cannot write the light plan: {e}", file=sys.stderr)
        return 2
    printed(problems, {"phase_dir": phase_dir})
    return 1 if problems else 0


def main(argv: list[str]) -> int:
    args, repo = parse(argv)
    if len(args) == 3 and args[0] == "light":
        return lightened(args[1], args[2], repo)
    if len(args) != 2 or args[0] not in COMMANDS:
        print(__doc__, file=sys.stderr)
        return 2
    cmd, path = args
    if cmd == "sketch" and (warning := hooks_warning()):
        print(warning, file=sys.stderr)
    if cmd == "rescore":
        return rescored(path, repo)
    try:
        data = load_json(path)
        problems = schema_problems(data, "terms" if cmd == "locate" else "form")
    except (OSError, ValueError) as e:
        print(f"cannot read: {e}", file=sys.stderr)
        return 2
    if problems:
        printed(problems, {"located": []} if cmd == "locate" else EMPTY)
        return 1
    if cmd == "locate":
        return located(data, repo, path)
    return estimated(cmd, data, repo, path)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
