import itertools
import os
import re

from pd.effects.system import Git

MARKER = "Implement with the implement-in-phases skill"  # in the header of every rendered phase file
PLANS = ".ai-scratchpad/plans"
PHASE_FILE = re.compile(r"(^|/)\d\d-[^/]*(/phase)?\.md$")
FINISHED = ("built", "reviewed")
LISTED = 50
START = """The phased-delivery plugin is enabled.
- Before the first edit of a change that touches more than one file, a shared contract or the architecture, start the plan-in-phases skill and run its estimate (plan-mode.py sketch: one short form and one command, at most 5 files read). Follow the mode it prints: direct work, a quick plan or a full plan. Only a one-file change that changes no contract skips the estimate.
- Use the implement-in-phases skill to build any phased plan. Never build phase files without it."""
REMINDER = ("phased-delivery: before the first edit of a change that touches more than one file, start the plan-in-phases "
            "skill, run its estimate (plan-mode.py sketch) and follow the mode it prints; to build or continue a phased "
            "plan, use the implement-in-phases skill.")
# broad on purpose: the estimate sends a small change back to direct work, so a match costs one estimate, not a plan
ASKS = re.compile(r"\b(plan|plans|planning|phase|phases|phased|stages|break (it|this|that) down|migrat[a-z]*|rewrite"
                  r"|refactor[a-z]*|implement[a-z]*|(add|build|extend|support)(s|ing)?"
                  r"|(creat|chang|updat|replac|integrat)(e|es|ing)|features?)\b", re.IGNORECASE)


def start_answer(_event: dict, git: Git) -> dict:
    """The answer to a SessionStart event, git at its cwd."""
    found = _unfinished(git)
    listed = ["", "Unfinished phased plans in this repository (phase file and status):", *found,
              "When the user wants this work continued, built or implemented, use implement-in-phases."] if found else []
    return _context("SessionStart", "\n".join([START, *listed]))


def prompt_answer(event: dict) -> dict | None:
    """The answer to a UserPromptSubmit event; None when its prompt asks for no change."""
    return _context("UserPromptSubmit", REMINDER) if ASKS.search(str(event.get("prompt", ""))) else None


def _context(name, text):
    return {"hookSpecificOutput": {"hookEventName": name, "additionalContext": text}}


def _unfinished(git):
    top = git.runner.run(["git", "-C", git.top, "rev-parse", "--show-toplevel"], git.top)
    if top.code:
        return []
    plans = os.path.join(top.out.strip(), PLANS)
    paths = [p for p in (*_in_repository(git), *_in_scratchpad(plans, git.top)) if PHASE_FILE.search(p)]
    statuses = ((p, _status(os.path.join(git.top, p))) for p in paths[:LISTED])
    return [f"- {p} ({status or 'no status'})" for p, status in statuses
            if status is not None and not status.startswith(FINISHED)]


def _in_repository(git):
    found = git.runner.run(["git", "-C", git.top, "grep", "-lz", "--untracked", "-F", MARKER, "--", "*.md",
                            f":(top,exclude){PLANS}"], git.top)
    return [p for p in found.out.split("\0") if p]


def _in_scratchpad(plans, start):
    """Git ignores this folder. Its archive holds plans put aside."""
    walked = itertools.chain.from_iterable(_markdown(os.path.join(plans, name)) for name in _plan_names(plans))
    return [os.path.relpath(p, start) for p in walked if _status(p) is not None]


def _plan_names(plans):
    return sorted(name for name in os.listdir(plans) if name != "archive") if os.path.isdir(plans) else []


def _markdown(folder):
    return [os.path.join(at, name) for at, _, names in sorted(os.walk(folder)) for name in names if name.endswith(".md")]


def _status(path):
    """The phase file's status, '' without one; None when the file is unreadable or no phase file."""
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            text = f.read()
    except OSError:
        return None
    found = re.search(r"^Status:\s*(.*)$", text, re.MULTILINE)
    return None if MARKER not in text else found[1].strip() if found else ""
