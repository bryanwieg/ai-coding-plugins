"""The allowance of new test cases: which cases are new, a phase's limit and the refusals over it. Pure functions."""
import collections

LIMIT = 2  # the most new cases a phase, or a branch without phases, may add


def added_cases(old: dict[str, list[str]], new: dict[str, list[str]]) -> dict[str, tuple[int, int]]:
    """Selector to (old, new) counts for each test with more cases in new than in old, old 0 for a new test. A test
    moved to another file under the same qualified name is the same test; a renamed one is new."""
    moved = _moves(old, new)
    counts = {sel: (len(old.get(moved.get(sel, sel), [])), len(rows)) for sel, rows in new.items()}
    return {sel: (was, now) for sel, (was, now) in counts.items() if now > was}


def _moves(old, new):
    """New selector to old one for each qualified name with exactly one unmatched selector on either side."""
    gone, come = _by_name(old.keys() - new.keys()), _by_name(new.keys() - old.keys())
    return {come[name][0]: gone[name][0] for name in come.keys() & gone.keys()
            if len(come[name]) == len(gone[name]) == 1}


def _by_name(selectors):
    named = collections.defaultdict(list)
    for sel in selectors:
        named[sel.partition("::")[2]].append(sel)
    return named


def phase_limit(build: dict) -> int:
    """The phase's effective allowance from build.json's keys: test_limit, 2 when absent or above 2."""
    limit = build.get("test_limit")
    return min(limit, LIMIT) if type(limit) is int and limit > 0 else LIMIT


def case_refusal(scope: str, allowed: int, cases: dict[str, int]) -> str:
    """The case-refusal line of cases (selector to count) when their sum is over allowed, else empty."""
    total = sum(cases.values())
    if total <= allowed:
        return ""
    named = ", ".join(f"{sel} ({n})" for sel, n in sorted(cases.items()))
    return f"adds {total} test cases, {scope} may add {allowed}: {named}"


def branch_refusals(charges: dict[str, dict[str, int]]) -> list[str]:
    """A case-refusal line for each phase over 2, and for the unphased cases (key `""`) over 0 beside a phase key,
    else over 2."""
    unphased = 0 if any(charges) else LIMIT
    lines = [case_refusal(phase or "unphased history", LIMIT if phase else unphased, cases)
             for phase, cases in charges.items()]
    return [line for line in lines if line]
