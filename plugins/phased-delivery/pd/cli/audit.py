"""Measure a whole repository against the practice limits and rank its hotspots.

Usage:
  python3 -m pd.cli.audit --repo DIR [--hotspots N] [--no-lint] [--review --available PATH [--table PATH]] [--out PATH]

Prints a Markdown report: ## Hotspots (the N files and functions with the
highest score, default 10), ## Findings (every finding, by file) and
## Not measured, then ## Helper candidates. Every listed non-test code file
(no documentation or data file) in any language that reads as UTF-8 text is
measured as new, so no finding compares with a base: its length always, the
other size limits only where a parser covers it (.py and .go). ## Not measured
lists the files that no parser or linter covers. --no-lint starts no command
of the registry's linters and leaves out the documentation and data files a
linters glob would add. A score sums 1 per low, 3 per medium
and 9 per high finding. --out also writes the report to PATH, which must be
outside DIR. --review runs the auditor with code-audit.md on each of
the top N hotspots, in a temporary copy of DIR's listed files, and adds their
findings under each hotspot as refactor suggestions. Each review runs on
claude-code or codex, whichever of the tools in the --available file the
drivers' choice by quota gives, with the pass role's pick of the models table
(--table, default the plugin's models.json). A review its tool refuses runs
again on the other tool. While every tool is out and one has a time it returns
at, the audit waits for it; when none has, the hotspots left are noted as not
reviewed, with each tool's reason. A pass that exits non-zero or gives no
valid structured report is noted as not reviewed. Settings come from DIR's
.phased-delivery/helpers.json. Never writes in DIR. Exit 2 on an invalid
settings file, an --out inside DIR, a DIR not in a git repository or
missing or invalid review inputs.
"""

import argparse
import os
import sys

from pd.data.settings import load_settings
from pd.effects.system import Git, Runner
from pd.render.audit import audit_report
from pd.services.audit import audit
from pd.services.models import MODELS_TABLE, load_available, load_models


def parse_args(argv: list[str]) -> argparse.Namespace:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--repo", required=True)
    p.add_argument("--hotspots", type=int, default=10)
    p.add_argument("--no-lint", action="store_true")
    p.add_argument("--review", action="store_true")
    p.add_argument("--available")
    p.add_argument("--table", default=MODELS_TABLE)
    p.add_argument("--out")
    a = p.parse_args(argv)
    if a.review and not a.available:
        p.error("--review needs --available")
    if a.review:
        for option, path, load in (("--available", a.available, load_available),
                                   ("--table", a.table, load_models)):
            try:
                load(path)
            except (ValueError, TypeError, AttributeError) as error:
                p.error(f"{option} {path}: {error}")
    return a


def main(argv: list[str]) -> int:
    prog = os.path.basename(sys.argv[0])
    a = parse_args(argv)
    try:
        found = Git(a.repo, Runner()).toplevel()
    except OSError:  # a missing folder or a file: git cannot start in it
        found = None
    if found is None:
        print(f"{prog}: --repo {a.repo} is not in a git repository", file=sys.stderr)
        return 2
    top = os.path.realpath(found)
    if a.out and os.path.commonpath([os.path.realpath(a.out), top]) == top:
        print(f"{prog}: --out {a.out} is inside {top}; the audit never writes in the repository", file=sys.stderr)
        return 2
    try:
        settings = load_settings(top, None)
    except ValueError as e:
        print(f"{prog}: {e}", file=sys.stderr)
        return 2
    audited = {**settings, "linters": []} if a.no_lint else settings
    text = audit_report(audit(top, audited, a.hotspots, (a.available, a.table) if a.review else None),
                        a.hotspots)
    print(text, end="")
    if a.out:
        with open(a.out, "w") as out:
            out.write(text)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
