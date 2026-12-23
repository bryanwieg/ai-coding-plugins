"""The allowance of new test cases: which cases are new, a phase's limit and the refusals over it. Pure functions."""


def added_cases(old: dict[str, list[str]], new: dict[str, list[str]]) -> dict[str, tuple[int, int]]:
    """Selector to (old, new) counts for each test with more cases in new than in old, old 0 for a new test. A test
    moved to another file under the same qualified name is the same test; a renamed one is new."""
    return {}


def phase_limit(build: dict) -> int:
    """The phase's effective allowance from build.json's keys: test_limit, 2 when absent or above 2."""
    return 2


def case_refusal(scope: str, allowed: int, cases: dict[str, int]) -> str:
    """The case-refusal line of cases (selector to count) when their sum is over allowed, else empty."""
    return ""


def branch_refusals(charges: dict[str, dict[str, int]]) -> list[str]:
    """A case-refusal line for each phase over 2, and for the unphased cases (key `""`) over 0 beside a phase key,
    else over 2."""
    return []
