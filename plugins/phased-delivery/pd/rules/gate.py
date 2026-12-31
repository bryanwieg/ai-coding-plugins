import ast
import itertools
import re

from pd.data.plan import is_test
from pd.data.records import stage_status
from pd.measure.python_items import defs
from pd.rules.case_limit import added_cases, case_refusal

TEST_DEF = re.compile(r"^[ \t]*(?:async[ \t]+)?def[ \t]+(test_\w+)|^func[ \t]+(Test\w+)", re.MULTILINE)


def is_cache(path: str) -> bool:
    parts = path.split("/")
    return "__pycache__" in parts or ".pytest_cache" in parts or path.endswith(".pyc")


def _in_dir(path: str, directory: str) -> bool:
    return directory == "." or (path + "/").startswith(directory + "/")


def scope(changed: list[str], brief: dict, fix: bool, fix_tests: list[str], plan_rel: str) -> tuple[list[str], list[str]]:
    """(outside, tests_outside): the changed paths the stage may not touch, and those outside the brief that a fix may
    change because fix_tests lists them; caches and the plan folder at plan_rel are in neither."""
    allowed = {f["path"] for f in brief["files"]}
    outside = [p for p in changed if p not in allowed and not is_cache(p) and not _in_dir(p, plan_rel)]
    tests = [p for p in outside if p in fix_tests] if fix and fix_tests else []
    return [p for p in outside if p not in tests], tests


def added_tests(texts: dict[str, tuple[str, str]]) -> list[str]:
    """The qualified selector of each test function the change of the test files texts ({path: (old, new)}) adds: a
    definition moved to another file under its qualified name is not added."""
    old = _defined({p: before for p, (before, _) in texts.items()})
    new = _defined({p: after for p, (_, after) in texts.items()})
    return sorted(added_cases(old, new))


def _defined(texts):
    """{selector: [selector]} of the test functions of texts ({path: text}), one case each, as added_cases takes them."""
    selectors = itertools.chain.from_iterable(_selectors(p, t) for p, t in texts.items())
    return {sel: [sel] for sel in selectors}


def _selectors(path, text):
    if not path.endswith(".py"):
        return [f"{path}::{a or b}" for a, b in TEST_DEF.findall(text)]
    try:
        tree = ast.parse(text)
    except (SyntaxError, ValueError):
        return []
    return [f"{path}::{q.replace('.', '::')}" for q, node in defs(tree.body, "")
            if not isinstance(node, ast.ClassDef) and node.name.startswith("test_")]


def outside_folder(cases: dict, folder: str) -> dict:
    return {sel: held for sel, held in cases.items() if not _in_dir(sel, folder)}


def call_cases(old: dict[str, list[str]], new: dict[str, list[str]], plan_rel: str) -> dict[str, int]:
    """Selector to the number of cases a call added; the plan folder at plan_rel is left out."""
    grown = added_cases(outside_folder(old, plan_rel), outside_folder(new, plan_rel))
    return {sel: now - was for sel, (was, now) in grown.items()}


def refused_cases(role: str, brief: dict, added: dict[str, int]) -> str:
    """The case-refusal line of the added cases role may not add to brief's stage, else empty: a builder of a `tests`
    stage only cases of the tests the brief writes, any other call none."""
    if role != "builder" or brief.get("kind") != "tests":
        return case_refusal(role, 0, added)
    listed = {t["test"].strip("`") for t in brief["tests"] if t["action"] == "writes"}
    return case_refusal("an unlisted test", 0, {sel: n for sel, n in added.items() if sel not in listed})


def brief_files(s: dict) -> list[str]:
    return [f["path"] for f in s["brief"]["files"]]


def allowed_paths(stages: dict, sid: str, record: dict, origin: str | None) -> set[str]:
    allowed = {*brief_files(stages[sid]), *record["preexisting"]}
    if origin == "stage-repair":
        return allowed
    return allowed.union(*(brief_files(s) for s in stages.values() if not s["record"].get("commit")))


def commit_paths(stage: dict, changed: list[str], record: dict, tests: list[str]) -> list[str]:
    now = set(changed) - set(record["preexisting"])
    return [p for p in brief_files(stage) + tests if p in now]


def requires_edits(stage: dict) -> bool:
    return not stage["brief"].get("session_only") and stage_status(stage) != "reopened"


def barred(kind: str | None, changed: list[str], refused: str) -> str:
    """The why of the changes a stage of kind may not make, else empty: a `tests` stage's changed non-test paths, then
    refused, the refusal of the added cases."""
    others = [p for p in changed if not is_test(p)] if kind == "tests" else []
    return f"changes non-test files: {', '.join(others)}" if others else refused


def verdict(exit: int, checks: list[dict], measured: list[dict], outside: list[str],
            barred: str = "") -> tuple[str, str]:
    """(result, why) of an attempt; barred is the why of the function barred, empty when nothing is."""
    return next((result, why) for hit, result, why in (
        (exit == 8, "stopped", "budget reached"),
        (exit != 0, "error", f"build exit {exit}"),
        (bool(outside), "failed", f"changed files outside the stage: {', '.join(outside)}"),
        (bool(barred), "failed", barred),
        (any(c["exit"] for c in checks), "failed", "check failed"),
        (any(f["level"] == "high" for f in measured), "failed", "measured"),
        (True, "accepted", "")) if hit)


TRIES = 3  # tries on one pick before one step up: a planning layer's, a build's and a review fix's
FAILED = ("failed", "rejected")


def used_up_by(attempts: list[dict], model: str, effort: str, revision: int) -> dict | None:
    """The pair's last attempt at revision once TRIES failed or were rejected, or one was accepted or stopped, else
    None; an error or blocked attempt counts for nothing, nor does a recheck, which calls no model."""
    tried = [x for x in attempts if (x["model"], x["effort"], x["revision"]) == (model, effort, revision)
             and x["result"] not in ("error", "blocked") and x.get("origin") != "recheck"]
    used = len(tried) >= TRIES or any(x["result"] not in FAILED for x in tried)
    return tried[-1] if used else None


def spend(spent: list[dict]) -> float:
    """The premium spend of runs and attempts: each premium one's cost, or its cap when the cost is unknown."""
    return sum((x["cost"] if x["cost"] is not None else x["cap"] or 0) for x in spent if x["premium"])


def reused(run: dict, stage: str, commands: list[str], fingerprint: str) -> list[dict]:
    """The checks of a builder's run, tails cleared, when they are the stage's commands, all passed and the
    tree's fingerprint is unchanged; else []."""
    checks = run.get("checks", [])
    matches = (run.get("stage") == stage and [c.get("cmd") for c in checks] == commands
               and all(c.get("exit") == 0 for c in checks) and run.get("fingerprint") == fingerprint)
    return [{**c, "tail": ""} for c in checks] if matches else []


def carried_by(stages: dict[str, dict], commit: str) -> str | None:
    """The stage one of whose attempts carries commit, which an attempt holds short, or None."""
    for sid, s in stages.items():
        if any(x["commit"] and commit.startswith(x["commit"]) for x in s["record"].get("attempts", [])):
            return sid
    return None
