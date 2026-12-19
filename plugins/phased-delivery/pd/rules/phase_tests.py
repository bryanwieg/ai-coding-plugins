"""The checks of the test writer's report against the phase's outcomes and the tests it wrote, the test reviewer's
verdicts and the removal of a test it removes.

Pure: no file, process or clock access.
"""

import ast
import itertools

from pd.rules.gate import TEST_DEF


def stage_tests(stages: dict) -> tuple[list[str], list[str]]:
    """(test files, outcome ids) of the tests the briefs of the stages of kind `tests` write."""
    briefs = [s["brief"] for s in stages.values() if s["brief"].get("kind") == "tests"]
    written = [t for t in itertools.chain.from_iterable(b.get("tests", []) for b in briefs) if t["action"] == "writes"]
    outcomes = sorted({t["outcome"] for t in written if "outcome" in t})
    return sorted({t["test"].strip("`").split("::", 1)[0] for t in written}), outcomes


def writer_problems(report: dict, outcomes: list[str], assertions: dict[str, list[str]], limit: int,
                    covered: tuple[str, ...] | list[str] = ()) -> list[str]:
    """One line per test over limit, per reported test that is no new test, per assertion of a test (assertions:
    {file::name: [line]}) no part lists, and per outcome in none of the tests, covered and skipped lists of the
    writer's report nor in covered, the outcomes the phase's tests stages cover."""
    tests = report.get("tests", [])
    listed = {t["test"]: _asserted(t) for t in tests}
    over = [f"more tests than the limit of {limit}: {t['test']}" for t in tests[limit:]]
    # a wrong id makes every assertion of the real test look unlisted, so name the ids the driver expects
    unlisted = [f"no new test is named {t}; name each test as one of: {', '.join(assertions) or 'none'}"
                for t in listed if t not in assertions]
    for key, lines in assertions.items():
        unlisted += [f"assertion not accounted for: {key} {line.strip()}" for line in lines
                     if line.strip() not in listed.get(key, set())]
    named = _named(report) | set(covered)
    missing = [f"outcome in none of tests, covered or skipped: {o}" for o in outcomes if o not in named]
    return over + unlisted + missing


def reviewer_verdicts(report: dict, tests: list[str]) -> dict[str, dict]:
    """{file::name: its report entry} per new test in tests, in their order; a test the report leaves out is keep,
    an entry naming no new test is dropped."""
    entries = {entry["test"]: entry for entry in report.get("tests", [])}
    return {t: entries.get(t) or {"test": t, "verdict": "keep", "failed": [], "cut": [], "reason": ""} for t in tests}


def drop_test(path: str, text: str, name: str) -> str:
    """text without the Python or Go test function name as added_tests names it, with the blank lines before it;
    ValueError when text defines no such test."""
    starts = [text.count("\n", 0, m.start()) for m in TEST_DEF.finditer(text) if name in m.groups()]
    if not starts:
        raise ValueError(f"{path} defines no test {name}")
    lines = text.splitlines(keepends=True)
    (first, last), filler = _python_span(path, lines, starts[0]) if path.endswith(".py") else _go_span(lines, starts[0])
    blanks = len(list(itertools.takewhile(lambda line: not line.strip(), reversed(lines[:first]))))
    return "".join(lines[:first - blanks] + filler + lines[last + 1:])


def _python_span(path, lines, start):
    """The first and last line index of the function defined at line index start, its decorators included, and the
    `pass` line that keeps its block valid when the function is the block's only statement."""
    tree = ast.parse("".join(lines), path)
    found = [n for n in ast.walk(tree)
             if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)) and n.lineno - 1 == start]
    if not found:
        raise ValueError(f"{path} defines no test function at line {start + 1}")
    node = found[0]
    alone = any(p is not tree and [node] in _blocks(p) for p in ast.walk(tree))
    indent = lines[start][:len(lines[start]) - len(lines[start].lstrip())]
    first = min([start] + [d.lineno - 1 for d in node.decorator_list])
    return (first, node.end_lineno - 1), [f"{indent}pass\n"] if alone else []


def _blocks(node):
    """The statement lists of node: its body, else and finally blocks, None for each it lacks."""
    return [getattr(node, field, None) for field in ("body", "orelse", "finalbody")]


def _go_span(lines, start):
    """The func line index start and the index of its closing brace line, and no filler lines."""
    # shortcut: assumes gofmt layout (closing brace alone at column 0), upgrade to a Go parser if tests are not gofmt'd
    one_line = lines[start].rstrip().endswith("}")
    return (start, start if one_line else next(i for i in range(start, len(lines)) if lines[i].startswith("}"))), []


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
