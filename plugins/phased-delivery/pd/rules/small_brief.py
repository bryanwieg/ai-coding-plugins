"""The brief the driver writes itself for a small outline stage, without a brief call."""

import fnmatch

from pd.rules.load import check_covers, no_load
from pd.rules.stage_checks import GOAL_MAX

EMPTY_CONTEXT = {"builds_on": [], "code_read": [], "design": []}
DONE_WHEN = "each file in files holds the change the title names"
OUT_OF_SCOPE = "any change to a file not in files"


def is_small(brief: dict) -> bool:
    """True when every `files` entry that carries load has `lines` `under 30`."""
    return brief.get("kind") != "tests" and all(f["lines"] == "under 30" for f in brief["files"] if not no_load(f))


def driver_brief(outline: dict, items: list[dict], rules: list[dict], test_command: str | None) -> dict | None:
    """The full brief of an outline with its checks and item answers; None when an item cannot be answered."""
    checks = _checks(outline, rules, test_command)
    if checks is None:
        return None
    answers = [_answer(i, checks) for i in items]
    if None in answers:
        return None
    return {**outline, "goal": outline["title"][:GOAL_MAX], "context": EMPTY_CONTEXT, "behaviour": [],
            "external_inputs": [], "done_when": [DONE_WHEN], "checks": checks, "out_of_scope": [OUT_OF_SCOPE],
            "item_answers": answers}


def _checks(outline, rules, test_command):
    """The test command followed by the tests of each check rule a created or edited file matches, once each; [] when
    no rule matches, so the whole suite never runs as a stage check; None when one matches and no test command is
    set."""
    paths = [f["path"] for f in outline["files"] if f["action"] != "delete"]
    tests = list(dict.fromkeys(r["tests"] for r in rules if _matches(r, paths)))
    if not tests:
        return []
    return [" ".join([test_command, *tests])] if test_command else None


def _matches(rule, paths):
    return any(fnmatch.fnmatch(p, rule["files"]) for p in paths)


def _answer(item, checks):
    """The answer to a kept or check item; None for any other kind or a check item with no command."""
    command = checks[0] if checks else ""
    if item["kind"] == "check" and command:
        return _answered(item, "in_checks", command, f"the check runs {item['rule']}'s tests")
    if item["kind"] != "kept":
        return None
    if item["file"] and command and check_covers([command], item["file"]):
        return _answered(item, "covered_by_check", command, f"the check covers {item['file']}")
    return _answered(item, "kept", "", "the outline keeps the fact")


def _answered(item, verdict, command, reason):
    return {"id": item["id"], "verdict": verdict, "reason": reason, "command": command, "file": ""}
