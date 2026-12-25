"""Check that an edit of comments and documents changed no code, and report overlong comments and document faults.

Usage:
  check-text.py unchanged [--base REV] [--repo DIR]
  check-text.py comments [--base REV] [--repo DIR]
  check-text.py documents [--repo DIR]

unchanged  names each file changed since REV (by default HEAD), untracked
           files included, whose code differs from REV.
comments   names each comment or docstring longer than the code it describes,
           in the tracked files, or with --base in the files changed since REV.
documents  names each file of docs_ai/ and docs/ that is too long or that
           index.md does not list, and each dead link of index.md.

Each runs in the repository holding --repo (by default the current folder) and
also names what it could not check. Exit 0 without a fault; 1 with one, a
`path:line: message` line for each; 2 when the check cannot run.
"""

import argparse
import sys

from pd.effects.system import Git, Runner
from pd.measure.prose import code_changes, document_faults, long_comments


def parse_args(argv: list[str]) -> argparse.Namespace:
    p = argparse.ArgumentParser(prog="check-text.py", description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="cmd", required=True)
    commands = {name: sub.add_parser(name) for name in COMMANDS}
    commands["unchanged"].add_argument("--base", default="HEAD", metavar="REV")
    commands["comments"].add_argument("--base", metavar="REV")
    for command in commands.values():
        command.add_argument("--repo", default=".", metavar="DIR")
    return p.parse_args(argv)


def _commit(git: Git, rev: str) -> str:
    # resolved here, as a revision that starts with a dash would reach git diff as an option
    return git.output("rev-parse", "--verify", "--end-of-options", f"{rev}^{{commit}}").strip()


def _changed(git: Git, commit: str) -> list[str]:
    # changed_since lists a renamed file only under its new path
    sources = git.output("diff", "--name-only", "--no-renames", "-z", commit).split("\0")
    return sorted({*git.changed_since(commit), *sources} - {""})


def _not_checked(paths: list[str]) -> list[str]:
    return [f"{p}: not checked for this language" for p in paths]


def cmd_unchanged(git: Git, a: argparse.Namespace) -> tuple[list[str], list[str]]:
    base = _commit(git, a.base)
    differing, unchecked = code_changes(git.top, base, _changed(git, base))
    return [f"{p}:1: code differs" for p in differing], _not_checked(unchecked)


def cmd_comments(git: Git, a: argparse.Namespace) -> tuple[list[str], list[str]]:
    paths = git.tracked() if a.base is None else _changed(git, _commit(git, a.base))
    faults, unchecked = long_comments(git.top, paths)
    return faults, _not_checked(unchecked)


def cmd_documents(git: Git, _: argparse.Namespace) -> tuple[list[str], list[str]]:
    faults, unindexed = document_faults(git.top)
    return faults, [f"{folder}: not checked, no index.md" for folder in unindexed]


COMMANDS = {"unchanged": cmd_unchanged, "comments": cmd_comments, "documents": cmd_documents}


def main(argv: list[str]) -> int:
    a = parse_args(argv)
    runner = Runner()
    try:
        top = Git(a.repo, runner).toplevel()
        if top is None:
            raise RuntimeError(f"--repo {a.repo} is in no git repository")
        faults, unchecked = COMMANDS[a.cmd](Git(top, runner), a)
    except (OSError, RuntimeError, ValueError) as error:
        print(f"text not checked: {error}", file=sys.stderr)
        return 2
    for line in faults + unchecked:
        print(line)
    return 1 if faults else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
