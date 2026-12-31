"""Print a plan's fact sheet as Markdown.

Usage:
  python3 -m pd.cli.assess_run PLAN_DIR [--repo R] [--transcripts DIR] [--codex-sessions DIR]
    [--fable-rates [--plans DIR]]

Planning sessions come from the Claude transcripts under --transcripts (default ~/.claude/projects) and the Codex logs
under --codex-sessions (default $CODEX_HOME/sessions, else ~/.codex/sessions) that name the plan; the driver's own
codex exec logs are not counted.

Gathers every fact about one plan's build from plan.json, each phase's phase.json, stage files and review files, and
the work report over the plan's commits. Works on a partly built plan: what is not recorded says None., not built or
unknown. Writes nothing unless --fable-rates: then, after the fact sheet, relearns the Fable week's rates from the
call folders of every plan under --plans (default PLAN_DIR's parent). Exit 0; 2 when plan.json is missing or
unreadable or the repository cannot be assessed.
"""

import argparse
import glob
import os
import sys

from pd.data.files import load_json
from pd.services.assess import fact_sheet
from pd.services.assess_load import relearn_rates


def main(argv: list[str]) -> int:
    prog = os.path.basename(sys.argv[0])
    p = argparse.ArgumentParser(prog=prog, description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("plan_dir")
    p.add_argument("--repo", default=".")
    p.add_argument("--transcripts", default=os.path.expanduser("~/.claude/projects"))
    codex_home = os.environ.get("CODEX_HOME") or os.path.join(os.path.expanduser("~"), ".codex")
    p.add_argument("--codex-sessions", default=os.path.join(codex_home, "sessions"))
    p.add_argument("--fable-rates", action="store_true")
    p.add_argument("--plans")
    args = p.parse_args(argv)
    plan_path = os.path.join(args.plan_dir, "plan.json")
    try:
        load_json(plan_path)
    except (OSError, ValueError) as e:
        print(f"{prog}: cannot read {plan_path}: {e}", file=sys.stderr)
        return 2
    try:
        sheet = fact_sheet(args.plan_dir, args.repo, args.transcripts, args.codex_sessions)
    except (OSError, RuntimeError) as e:
        print(f"{prog}: cannot assess {args.repo}: {e}", file=sys.stderr)
        return 2
    sys.stdout.write(sheet)
    if args.fable_rates:
        top = args.plans or os.path.dirname(os.path.abspath(args.plan_dir))
        relearn_rates(sorted(os.path.dirname(path) for path in glob.glob(os.path.join(top, "*", "plan.json"))))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
