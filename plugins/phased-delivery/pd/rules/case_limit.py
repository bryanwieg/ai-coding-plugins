import collections

LIMIT = 2  # the most new cases a phase, or a branch without phases, may add


def added_cases(old: dict[str, list[str]], new: dict[str, list[str]]) -> dict[str, tuple[int, int]]:
    """Selector to (old, new) counts for each test with more cases in new than in old, old 0 for a new test. A test
    moved to another file under the same qualified name is the same test; a renamed one is new."""
    moved = _moves(old, new)
    counts = {sel: (len(old.get(moved.get(sel, sel), [])), len(rows)) for sel, rows in new.items()}
    return {sel: (was, now) for sel, (was, now) in counts.items() if now > was}


def _moves(old, new):
    gone, come = _by_name(old.keys() - new.keys()), _by_name(new.keys() - old.keys())
    return {come[name][0]: gone[name][0] for name in come.keys() & gone.keys()
            if len(come[name]) == len(gone[name]) == 1}


def _by_name(selectors):
    named = collections.defaultdict(list)
    for sel in selectors:
        named[sel.partition("::")[2]].append(sel)
    return named


def phase_limit(build: dict) -> int:
    """The test_limit of build.json's keys; LIMIT when it is absent, invalid or larger."""
    limit = build.get("test_limit")
    return min(limit, LIMIT) if type(limit) is int and limit >= 0 else LIMIT


def case_refusal(scope: str, allowed: int, cases: dict[str, int]) -> str:
    """Empty when the counts of cases (selector to count) add up to at most allowed."""
    total = sum(cases.values())
    if total <= allowed:
        return ""
    named = ", ".join(f"{sel} ({n})" for sel, n in sorted(cases.items()))
    return f"adds {total} test cases, {scope} may add {allowed}: {named}"


def branch_refusals(charges: dict[str, dict[str, int]]) -> list[str]:
    """charges maps a phase to its cases; the unphased cases (key `""`) may add none beside a phase key, else LIMIT."""
    unphased = 0 if any(charges) else LIMIT
    lines = [case_refusal(phase or "unphased history", LIMIT if phase else unphased, cases)
             for phase, cases in charges.items()]
    return [line for line in lines if line]
