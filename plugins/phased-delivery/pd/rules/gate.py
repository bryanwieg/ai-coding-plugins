"""The gate's decisions: which changed paths fall outside a stage, an attempt's result, whether a pair may
try a stage again, the premium spend and whether a builder's checks may be reused. Pure functions of records
and paths."""

from pd.data.plan import is_test


def _is_cache(path: str) -> bool:
    parts = path.split("/")
    return "__pycache__" in parts or ".pytest_cache" in parts or path.endswith(".pyc")


def _in_dir(path: str, directory: str) -> bool:
    return directory == "." or (path + "/").startswith(directory + "/")


def scope(changed: list[str], brief: dict, fix: bool, fix_tests: list[str], plan_rel: str) -> tuple[list[str], list[str]]:
    """(outside, tests_outside): the changed paths the stage may not touch, and the test paths among them
    a fix with fix_tests, the test paths it may change outside brief, takes instead; caches and the plan folder at plan_rel are never outside."""
    allowed = {f["path"] for f in brief["files"]}
    outside = [p for p in changed if p not in allowed and not _is_cache(p) and not _in_dir(p, plan_rel)]
    tests = [p for p in outside if is_test(p)] if fix and fix_tests else []
    return [p for p in outside if p not in tests], tests


def verdict(exit: int, checks: list[dict], measured: list[dict], outside: list[str]) -> tuple[str, str]:
    """(result, why) of an attempt: stopped on build exit 8, error on another non-zero exit, failed on
    outside paths, a failed check or a high measured finding, else accepted."""
    return next((result, why) for hit, result, why in (
        (exit == 8, "stopped", "budget reached"),
        (exit != 0, "error", f"build exit {exit}"),
        (bool(outside), "failed", f"changed files outside the stage: {', '.join(outside)}"),
        (any(c["exit"] for c in checks), "failed", "check failed"),
        (any(f["level"] == "high" for f in measured), "failed", "measured"),
        (True, "accepted", "")) if hit)


def can_try(attempts: list[dict], model: str, effort: str, revision: int) -> dict | None:
    """The attempt that already tried the pair at revision with a result other than error or blocked, or None."""
    return next((x for x in attempts if (x["model"], x["effort"], x["revision"]) == (model, effort, revision)
                 and x["result"] not in ("error", "blocked")), None)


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
