"""Hold direct work to the allowance of new test cases and the code measures.

Usage:
  case-gate.py check --base REV [--head REV] [--repo DIR]
  case-gate.py hook
  case-gate.py prompt
  case-gate.py edit
  case-gate.py stop
  case-gate.py start
  case-gate.py remind

check   judges the change from the merge base of --base and --head (by default
        HEAD) to --head, in the repository holding --repo (by default the
        current folder): its surviving new test cases and its high findings.
        Files not measured are named on stderr. Exit 0 with no refusal; 1 with
        a line for each; 2 when the change cannot be counted or measured.

The others read a hook event as JSON on stdin and print their answer as JSON,
or nothing when there is none:

hook    PreToolUse for Bash and the edit tools: the denial of a git commit that check would
        refuse, or a warning when there is no branch to compare it with.
        Where .sandbox/block-session-edits is present, every commit is denied,
        as are Edit, Write, NotebookEdit and apply_patch on a repository file
        outside .ai-scratchpad/; an edit that cannot be judged is denied.
        Exit 0.
prompt  UserPromptSubmit: records the start of the turn and prints nothing.
edit    PostToolUse: the high findings in the files just changed.
stop    Stop: sends the turn back once for the high findings of the whole
        change, else tells the user what is left.

start   SessionStart: how to start planned work, and the unfinished plans. It also
        renews the Codex approvals of the plugin's hooks that an update voided.
remind  UserPromptSubmit: the planning reminder for a prompt asking for a change.

All but check and hook exit 0, or 1 with one line on stderr on an error.
"""

import argparse
import json
import sys

from pd.effects.codex_app import renew_hook_trust
from pd.effects.system import Git, Runner
from pd.services.commit_preview import NOT_JUDGED, hook_decision
from pd.services.direct_work import change_refusals, edit_answer, mark_prompt, stop_answer
from pd.services.reminders import prompt_answer, start_answer
from pd.services.session_edits import edit_decision


def parse_args(argv: list[str]) -> argparse.Namespace:
    p = argparse.ArgumentParser(prog="case-gate.py", description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="cmd", required=True)
    check = sub.add_parser("check")
    check.add_argument("--base", required=True, metavar="REV")
    check.add_argument("--head", default="HEAD", metavar="REV")
    check.add_argument("--repo", default=".", metavar="DIR")
    for event_command in ("hook", *ANSWERS):
        sub.add_parser(event_command)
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
        lines, unmeasured = change_refusals(git, _commit(git, a.base), _commit(git, a.head))
    except (OSError, RuntimeError, ValueError) as error:
        print(f"{NOT_JUDGED}: {error}", file=sys.stderr)
        return 2
    for entry in unmeasured:
        print(f"not measured: {entry}", file=sys.stderr)
    for line in lines:
        print(line)
    return 1 if lines else 0


def _event() -> dict:
    event = json.load(sys.stdin.buffer)
    if not isinstance(event, dict):
        raise ValueError("not a JSON object")
    cwd = event.get("cwd")
    return {**event, "cwd": cwd if isinstance(cwd, str) else ""}


def cmd_hook(_: argparse.Namespace) -> int:
    try:
        event = _event()
    except (ValueError, RecursionError) as error:
        print(f"case-gate.py: the hook event on stdin is unreadable, so nothing was checked: {error}", file=sys.stderr)
        return 0
    git = Git(event["cwd"], Runner())
    answer = hook_decision(event, git) or edit_decision(event, git)
    if answer:
        print(json.dumps(answer))
    return 0


def cmd_answer(a: argparse.Namespace) -> int:
    try:
        event = _event()
        answer = ANSWERS[a.cmd](event, Git(event["cwd"], Runner()))
    except Exception as error:  # noqa: BLE001 -- the hook's contract: any error is one line and exit 1
        print(f"case-gate.py {a.cmd}: {' '.join(str(error).split())}", file=sys.stderr)
        return 1
    if answer:
        print(json.dumps(answer))
    return 0


def _start(event: dict, git: Git) -> dict | None:
    renew_hook_trust(timeout=5)  # the hook is stopped after 10 seconds
    return start_answer(event, git)


ANSWERS = {"prompt": lambda event, _: mark_prompt(event), "edit": edit_answer, "stop": stop_answer,
           "start": _start, "remind": lambda event, _: prompt_answer(event)}
COMMANDS = {"check": cmd_check, "hook": cmd_hook, **dict.fromkeys(ANSWERS, cmd_answer)}


def main(argv: list[str]) -> int:
    a = parse_args(argv)
    return COMMANDS[a.cmd](a)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
