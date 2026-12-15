"""The checks of the test writer's report against the phase's outcomes and the tests it wrote.

Pure: no file, process or clock access.
"""


def writer_problems(report: dict, outcomes: list[str], assertions: dict[str, list[str]], limit: int) -> list[str]:
    """One line per test over limit, per assertion of a test (assertions: {file::name: [line]}) no part lists, and
    per outcome in none of the tests, covered and skipped lists of the writer's report."""
    tests = report.get("tests", [])
    listed = {t["test"]: _asserted(t) for t in tests}
    over = [f"more tests than the limit of {limit}: {t['test']}" for t in tests[limit:]]
    unlisted = []
    for key, lines in assertions.items():
        unlisted += [f"assertion not accounted for: {key} {line.strip()}" for line in lines
                     if line.strip() not in listed.get(key, set())]
    named = _named(report)
    missing = [f"outcome in none of tests, covered or skipped: {o}" for o in outcomes if o not in named]
    return over + unlisted + missing


def _asserted(test):
    """The stripped assertion lines the parts of one reported test list."""
    lines = set()
    for part in test.get("parts", []):
        lines |= {line.strip() for line in part.get("asserts", [])}
    return lines


def _named(report):
    """The outcome ids the report's tests, covered and skipped lists name."""
    named = {entry["outcome"] for entry in report.get("covered", []) + report.get("skipped", [])}
    for test in report.get("tests", []):
        named |= set(test.get("outcomes", []))
    return named
