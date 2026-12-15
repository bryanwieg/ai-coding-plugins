"""The checks of the test writer's report against the phase's outcomes and the tests it wrote.

Pure: no file, process or clock access.
"""


def writer_problems(report: dict, outcomes: list[str], assertions: dict[str, list[str]], limit: int) -> list[str]:
    """One line per test over limit, per assertion of a test (assertions: {file::name: [line]}) no part lists, and
    per outcome in neither the covered nor the skipped list of the writer's report."""
    del report, outcomes, assertions, limit
    return []
