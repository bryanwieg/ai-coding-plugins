"""The gate's decisions: which changed paths fall outside a stage, an attempt's result, whether a pair may
try a stage again, and the premium spend. Pure functions of records and paths."""


def scope(changed: list[str], brief: dict, fix: bool, fix_tests: bool, plan_rel: str) -> tuple[list[str], list[str]]:
    """(outside, tests_outside): the changed paths the stage may not touch, and the test paths among them
    a fix with fix_tests takes instead; caches and the plan folder at plan_rel are never outside."""
    raise NotImplementedError("pd.rules.gate.scope")


def verdict(exit: int, checks: list[dict], measured: list[dict], outside: list[str]) -> tuple[str, str]:
    """(result, why) of an attempt: stopped on build exit 8, error on another non-zero exit, failed on
    outside paths, a failed check or a high measured finding, else accepted."""
    raise NotImplementedError("pd.rules.gate.verdict")


def can_try(attempts: list[dict], model: str, effort: str, revision: int) -> dict | None:
    """The attempt that already tried the pair at revision with a result other than error, or None."""
    raise NotImplementedError("pd.rules.gate.can_try")


def spend(spent: list[dict]) -> float:
    """The premium spend of runs and attempts: each premium one's cost, or its cap when the cost is unknown."""
    raise NotImplementedError("pd.rules.gate.spend")
