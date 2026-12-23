"""The gate's decisions: which changed paths fall outside a stage, an attempt's result, whether a pair may
try a stage again, the premium spend and whether a builder's checks may be reused. Pure functions of records
and paths."""
import itertools
import re

from pd.data.plan import is_test

TEST_DEF = re.compile(r"^[ \t]*(?:async[ \t]+)?def[ \t]+(test_\w+)|^func[ \t]+(Test\w+)", re.MULTILINE)


def is_cache(path: str) -> bool:
    """Whether path is a Python or pytest cache file, which neither the gate nor the baseline counts as a change."""
    parts = path.split("/")
    return "__pycache__" in parts or ".pytest_cache" in parts or path.endswith(".pyc")


def _in_dir(path: str, directory: str) -> bool:
    return directory == "." or (path + "/").startswith(directory + "/")


def scope(changed: list[str], brief: dict, fix: bool, fix_tests: list[str], plan_rel: str) -> tuple[list[str], list[str]]:
    """(outside, tests_outside): the changed paths the stage may not touch, and the test paths among them
    a fix with fix_tests, the test paths it may change outside brief, takes instead; caches and the plan folder at plan_rel are never outside."""
    allowed = {f["path"] for f in brief["files"]}
    outside = [p for p in changed if p not in allowed and not is_cache(p) and not _in_dir(p, plan_rel)]
    tests = [p for p in outside if p in fix_tests] if fix and fix_tests else []
    return [p for p in outside if p not in tests], tests


def added_tests(texts: dict[str, tuple[str, str]]) -> list[str]:
    """The `path::name` of each test function the new text of a test file defines that no old text of texts
    ({path: (old, new)}) defines: a test moved between files or kept under its name is not added."""
    old = set(_test_names("\n".join(before for before, _ in texts.values())))
    return sorted(itertools.chain.from_iterable(_added(p, texts[p][1], old) for p in texts))


def _added(path, text, old):
    return [f"{path}::{n}" for n in _test_names(text) if n not in old]


def _test_names(text):
    return list(dict.fromkeys(a or b for a, b in TEST_DEF.findall(text)))


def barred(kind: str | None, changed: list[str], added: list[str]) -> str:
    """The why of the changes a stage of kind may not make, else "": a `tests` stage's changed non-test paths, any
    other stage's added tests (builders write none)."""
    if kind == "tests":
        others = [p for p in changed if not is_test(p)]
        return f"changes non-test files: {', '.join(others)}" if others else ""
    return f"adds tests: {', '.join(added)}" if added else ""


def verdict(exit: int, checks: list[dict], measured: list[dict], outside: list[str],
            barred: str = "") -> tuple[str, str]:
    """(result, why) of an attempt: stopped on build exit 8, error on another non-zero exit, failed on
    outside paths, barred's why when not empty, a failed check or a high measured finding, else accepted."""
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


def can_try(attempts: list[dict], model: str, effort: str, revision: int) -> dict | None:
    """The last attempt of a pair that is used up at revision, by TRIES failed or rejected attempts or by one that was
    accepted or stopped, or None when the pair may try; an error or blocked attempt counts for nothing."""
    tried = [x for x in attempts if (x["model"], x["effort"], x["revision"]) == (model, effort, revision)
             and x["result"] not in ("error", "blocked")]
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
